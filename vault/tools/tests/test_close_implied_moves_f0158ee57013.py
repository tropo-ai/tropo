"""Task f0158ee57013, option 2 — a done close from new or accepted records the moves it implies.

Filed by argus-a204 after spec B's first real use refused a landed task at 'new' (the machine
declares close-done only from active, and nothing writes accept or start). Built by talos-t100 on
Mike's word, 2026-09-29 ("You can build 0158ee57013 option 2 now"), with A204's rulings the same
hour (evt_b51c083be28ac6fe_00001841): (a) a done close completes every live acceptance record,
another agent's with a note that the close ended it; (b) the implied accept sets owner when the
task has none, never overwriting one. Round two folds the review recorded on sa.skeptic 232
(21 confirmed findings): the accepted path's processor, every spelling of the closer, a rewrite
that must read back, and a test for each mutation a non-author found green.

Every test runs in spec B's streams-mode surrogate Studio (tests.test_v1102_rest_b_f0153c38450b),
through the product's own entry point as a subprocess, and reads the record, the generated
section and the bus. A few run that entry point with one function replaced (the clock, a writer),
the only way to reach a state no input produces. The controls are
tests/mutate_close_implied_moves_f0158ee57013.py.

Run under both runners and read the count: 0 tests is empty, never OK.
    cd vault/tools && python3 -m unittest tests.test_close_implied_moves_f0158ee57013 -v
    cd vault/tools && python3 -m pytest -q tests/test_close_implied_moves_f0158ee57013.py
"""
from __future__ import annotations

import subprocess
import sys
import unittest

import yaml

try:
    from .test_v1102_rest_b_f0153c38450b import CLOSE_KEYS, TODAY, TOOLS, _Surrogate
    from .test_customer_event_bus import AGENTS, _clean_env
except ImportError:
    from test_v1102_rest_b_f0153c38450b import CLOSE_KEYS, TODAY, TOOLS, _Surrogate
    from test_customer_event_bus import AGENTS, _clean_env

#: The principals the surrogate registers (spec B's PRINCIPALS): the closer is carol by default.
CAROL, BOB, ALICE = "c0c0c0c0", "b0b0b0b0", "a1a1a1a1"
#: carol's other spellings: her agent entry, her door party and her agent-root (the surrogate's
#: AGENTS table, test_customer_event_bus.py).
CAROL_ENTRY, CAROL_PARTY, CAROL_ROOT = AGENTS["carol"][0], AGENTS["carol"][1], AGENTS["carol"][2]
BOB_ROOT = AGENTS["bob"][2]


def written(before: dict, after: dict) -> set:
    """Keys whose value changed or that appeared (spec B's AC4 reading)."""
    return ({key for key in set(before) | set(after) if before.get(key) != after.get(key)}
            | (set(after) - set(before)))


def move_yaml(move_id: str, frm: str, to: str, *, gate: str = "acceptance-record",
              resolution: str = "null", principal_only: str = "false",
              legacy_default: str = "false") -> str:
    """One lifecycle_machine move, in the capsule's own shape."""
    return (f"    - move_id: {move_id}\n      from: {frm}\n      to: {to}\n      label: {move_id}\n"
            f"      direction: forward\n      confirm: false\n      resolution: {resolution}\n"
            f"      gate: {gate}\n      warning: null\n      principal_only: {principal_only}\n"
            f"      legacy_default: {legacy_default}\n")


class _Implied(_Surrogate):
    def closed(self, uid: str, *args: str, as_: str = "carol"):
        done = self.studio.close(uid, "done", "--verifier", "bob", *args, as_=as_)
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        self.assertClosed(uid, done)
        return done

    def rows(self, uid: str) -> list:
        return self.studio.front(uid).get("accepted_by") or []

    def capsule(self, *replacements: tuple[str, str]) -> None:
        """This Studio's task capsule with each (old, new) applied; each old appears once."""
        path = self.root / "vault" / "capsules" / "tropo-task.capsule.md"
        text = path.read_text(encoding="utf-8")
        for old, new in replacements:
            self.assertEqual(text.count(old), 1, old)
            text = text.replace(old, new)
        path.write_text(text, encoding="utf-8")

    def add_states(self, *states: str) -> None:
        """Declare extra non-terminal states where the parser requires them: the canonical
        enum, the machine's states in the same order, and the to-do rollup."""
        self.capsule(
            ("    - active\n    - closed\n",
             "    - active\n    - closed\n" + "".join(f"    - {s}\n" for s in states)),
            ("    - {value: closed, label: Closed, terminal: true}\n",
             "    - {value: closed, label: Closed, terminal: true}\n"
             + "".join(f"    - {{value: {s}, label: {s}, terminal: false}}\n" for s in states)),
            ("  to-do:\n    - new\n    - accepted\n",
             "  to-do:\n    - new\n    - accepted\n" + "".join(f"    - {s}\n" for s in states)))

    def add_moves(self, *moves: str) -> None:
        self.capsule(("  moves:\n", "  moves:\n" + "".join(moves)))

    def agent(self, slug: str, entry: str, party: str, root: str, principal: str | None = None,
              padding: str = ""):
        """One more agent the emit door resolves, with or without a principal; `padding` lines
        sit before the agent-root line, as a real unified entry's charter fields do."""
        (self.root / "vault" / "agents" / f"{entry}.md").write_text(
            f"---\nuid: {entry}\nagent: {slug}\nparty_uid: {party}\n{padding}agent_root_uid: {root}\n"
            f"current_activation_uid: {root[:4]}3333\n---\n", encoding="utf-8")
        if principal:
            (self.root / "vault" / "files" / f"{principal}.md").write_text(
                f"---\nuid: '{principal}'\ntype: principal\nname: {slug}\nprincipal_class: agent\n"
                f"status: active\n---\n", encoding="utf-8")

    def raw_task(self, uid: str, front: str, body: str = "Fixture task.\n") -> None:
        """A task whose front matter after the fixed head is exactly `front`, byte for byte:
        the shapes Studio.task cannot write (a key line with nothing after the colon, rows at
        column 0, a blank line inside a block)."""
        self.studio.path(uid).write_text(
            f"---\nuid: '{uid}'\ntype: task\ntitle: Task {uid}\nrequested_by: bob\n"
            f"created: '{TODAY}'\nstate: active\n{front}---\n\n{body}", encoding="utf-8")

    def run_patched(self, patch: str, *args: str) -> subprocess.CompletedProcess:
        """The product's own main(), in a fresh interpreter, with `patch` applied to the loaded
        module `m` first: the one way to reach a clock or a writer no input produces."""
        tool = self.root / "vault" / "tools" / "tropo-close-task.py"
        script = ("import datetime, importlib.util, sys\n"
                  f"spec = importlib.util.spec_from_file_location('close_task', {str(tool)!r})\n"
                  "m = importlib.util.module_from_spec(spec)\n"
                  "spec.loader.exec_module(m)\n" + patch + "\nsys.exit(m.main(sys.argv[1:]))\n")
        return subprocess.run([sys.executable, "-B", "-c", script, *args], cwd=self.root,
                              capture_output=True, text=True, env=_clean_env(), timeout=300)


# ---------------------------------------------------------------------------
# Verification 1 — a new or accepted task closes as done in one call; the record and the event
# show the implied moves with the closing agent as acceptor and one clock.
# ---------------------------------------------------------------------------

class DoneCloseImpliesTheMoves(_Implied):
    def test_new_task_closes_done_in_one_call(self):
        self.studio.task("7f000001", status="new", owner=None)
        done = self.closed("7f000001")
        front = self.studio.front("7f000001")
        day = front["closed_at"][:10]
        # .get() throughout: a regression that drops a key must fail by assertion, not by error.
        rows = self.rows("7f000001")
        self.assertEqual(len(rows), 1, rows)
        record = rows[0]
        self.assertEqual({key: record.get(key) for key in
                          ("accepted_by_uid", "date_accepted", "date_completed", "date_rejected")},
                         {"accepted_by_uid": CAROL, "date_accepted": day, "date_completed": day,
                          "date_rejected": None})
        self.assertIn("implied the moves accept, start", record.get("notes") or "")
        self.assertEqual(front.get("owner"), "carol")               # ruling (b), the slug
        text = self.studio.path("7f000001").read_text(encoding="utf-8")
        self.assertIn("\naccepted_by:\n  - accepted_by_uid: ", text)   # a block list, as by hand
        self.assertIn("\nowner: carol\n", text)                        # bare, as hand-written
        section = self.studio.sections("7f000001")[0]
        self.assertEqual((section["move"], section["implied_moves"]), ("close-done", ["accept", "start"]))
        events = self.studio.closed_events("7f000001")
        self.assertEqual(len(events), 1)
        self.assertEqual(set(events[0]["data"]), CLOSE_KEYS)
        self.assertEqual(events[0]["data"]["implied_moves"], ["accept", "start"])
        self.assertIn("after the implied moves accept, start, the closer recorded as the acceptor",
                      done.stdout)

    def test_accepted_task_with_no_live_record_records_the_closer(self):
        """The implied start needs a processor; with no live record, the closer is it."""
        self.studio.task("7f000002", status="accepted")
        done = self.closed("7f000002")
        rows = self.rows("7f000002")
        self.assertEqual([row.get("accepted_by_uid") for row in rows], [CAROL], rows)
        self.assertIn("no live acceptance record was its processor", rows[0].get("notes") or "")
        self.assertEqual(self.studio.front("7f000002").get("owner"), "alice")
        self.assertEqual(self.studio.sections("7f000002")[0]["implied_moves"], ["start"])
        self.assertEqual(self.studio.closed_events("7f000002")[0]["data"]["implied_moves"], ["start"])
        self.assertIn("after the implied moves start, the closer recorded as the acceptor", done.stdout)

    def test_accepted_task_whose_only_record_is_rejected_records_the_closer(self):
        self.studio.task("7f00000b", status="accepted", accepted_by=(
            '[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01", '
            '"date_rejected": "2026-09-02"}]'))
        self.closed("7f00000b")
        self.assertEqual([row.get("accepted_by_uid") for row in self.rows("7f00000b")], [BOB, CAROL])

    def test_accepted_task_with_a_live_processor_claims_no_acceptor(self):
        """Another agent's live record is start's processor: it is completed and noted, and the
        success line says nothing about the closer being recorded (it was not)."""
        self.studio.task("7f00000c", status="accepted",
                         accepted_by='[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01"}]')
        done = self.closed("7f00000c")
        rows = self.rows("7f00000c")
        self.assertEqual([row.get("accepted_by_uid") for row in rows], [BOB], rows)
        self.assertIn("not this acceptor's own statement", rows[0].get("notes") or "")
        self.assertIn("after the implied moves start", done.stdout)
        self.assertNotIn("recorded as the acceptor", done.stdout)

    def test_active_task_implies_none(self):
        self.studio.task("7f000003")
        done = self.closed("7f000003")
        self.assertNotIn("accepted_by", self.studio.front("7f000003"))
        self.assertEqual(self.studio.sections("7f000003")[0]["implied_moves"], [])
        self.assertEqual(self.studio.closed_events("7f000003")[0]["data"]["implied_moves"], [])
        self.assertNotIn("implied moves", done.stdout)
        self.assertNotIn("recorded as the acceptor", done.stdout)

    def test_owner_is_never_overwritten(self):
        self.studio.task("7f000004", status="new")      # the fixture's default owner, alice
        self.closed("7f000004")
        self.assertEqual(self.studio.front("7f000004").get("owner"), "alice")
        self.assertEqual([row.get("accepted_by_uid") for row in self.rows("7f000004")], [CAROL])

    def test_an_empty_or_null_owner_is_materialized(self):
        for uid, owner in (("7f000008", "''"), ("7f000009", "null")):
            with self.subTest(owner=owner):
                self.studio.task(uid, status="new", owner=owner)
                self.closed(uid)
                self.assertEqual(self.studio.front(uid).get("owner"), "carol")

    def test_owner_is_written_only_at_the_implied_accept(self):
        for uid, status in (("7f00000d", "accepted"), ("7f00000e", "active")):
            with self.subTest(status=status):
                self.studio.task(uid, status=status, owner=None)
                self.closed(uid)
                self.assertNotIn("owner", self.studio.front(uid))

    def test_only_the_capsules_fields_are_written(self):
        capsule = TOOLS.parent / "capsules" / "tropo-task.capsule.md"
        text = capsule.read_text(encoding="utf-8")
        declared = set(yaml.safe_load(text[4:text.index("\n---\n", 3)])["tool_written_close_fields"])
        self.studio.task("7f000005", status="new", owner=None)
        before = self.studio.front("7f000005")
        self.closed("7f000005", "--evidence", "e1")
        # accepted_by and owner are the task capsule's own fields (§2), written by its accept move.
        self.assertEqual(written(before, self.studio.front("7f000005")),
                         declared | {"status", "resolution", "verifier", "modified", "modified_by",
                                     "accepted_by", "owner"})

    def test_lost_emit_is_resent_with_its_implied_moves(self):
        self.studio.task("7f000006", status="new")
        with self.studio.emit_fails():
            done = self.studio.close("7f000006", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 3, done.stderr)
        after_close = self.studio.bytes("7f000006")
        done = self.studio.close("7f000006", "done")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.studio.bytes("7f000006"), after_close, "the re-send wrote the record")
        events = self.studio.closed_events("7f000006")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["data"]["implied_moves"],
                         self.studio.sections("7f000006")[0]["implied_moves"])
        self.assertEqual(events[0]["data"]["implied_moves"], ["accept", "start"])

    def test_section_from_before_the_key_resends_empty(self):
        """A close stored before f0158ee57013 has no implied_moves line: its re-send says []."""
        self.studio.task("7f000007")
        with self.studio.emit_fails():
            done = self.studio.close("7f000007", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 3, done.stderr)
        path = self.studio.path("7f000007")
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("\n- implied_moves: []\n"), 1)
        path.write_text(text.replace("\n- implied_moves: []\n", "\n"), encoding="utf-8")
        done = self.studio.close("7f000007", "done")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = self.studio.closed_events("7f000007")[0]["data"]
        self.assertEqual(set(data), CLOSE_KEYS)
        self.assertEqual(data["implied_moves"], [])

    def test_one_clock_for_the_record_and_closed_at(self):
        """A second reading of the clock straddling midnight would date the acceptance record a
        day after closed_at; one reading dates both."""
        self.studio.task("7f00000a", status="new")
        done = self.run_patched(
            "utc = datetime.timezone.utc\n"
            "instants = iter([datetime.datetime(2026, 9, 29, 23, 59, 59, tzinfo=utc),\n"
            "                 datetime.datetime(2026, 9, 30, 0, 0, 1, tzinfo=utc)])\n"
            "m.utc_now = lambda: next(instants)",
            "7f00000a", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        front = self.studio.front("7f00000a")
        self.assertEqual(front.get("closed_at"), "2026-09-29T23:59:59Z")
        self.assertEqual([(row.get("date_accepted"), row.get("date_completed"))
                          for row in front.get("accepted_by") or []], [("2026-09-29", "2026-09-29")])

    def test_a_closer_already_live_at_new_gets_no_second_record(self):
        self.studio.task("7f00000f", status="new",
                         accepted_by='[{"accepted_by_uid": "carol", "date_accepted": "2026-09-01"}]')
        self.closed("7f00000f")
        rows = self.rows("7f00000f")
        self.assertEqual(len(rows), 1, rows)
        self.assertEqual(rows[0].get("accepted_by_uid"), "carol")
        self.assertTrue(rows[0].get("date_completed"))
        self.assertNotIn("notes", rows[0])


# ---------------------------------------------------------------------------
# Verification 2 and 3 — only a done close implies moves, only by a chain the machine leaves
# unique, and only through moves the tool can honour; close-rejected and close-cancelled are
# unchanged.
# ---------------------------------------------------------------------------

class OnlyADoneCloseImpliesMoves(_Implied):
    def refused(self, uid: str, *words: str, resolution: str = "done"):
        before = self.studio.bytes(uid)
        done = self.studio.close(uid, resolution, "--verifier", "bob")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertUnchanged(uid, before, done)
        for word in words:
            self.assertIn(word, done.stderr)
        self.assertEqual(self.studio.closed_events(uid), [])

    def test_cancel_from_new_is_still_refused(self):
        self.studio.task("7f000011", status="new")
        self.refused("7f000011", "from 'new' it declares: rejected", resolution="cancelled")

    def test_reject_and_cancel_moves_are_unchanged(self):
        self.studio.task("7f000012", status="new", owner=None)
        self.studio.task("7f000013",
                         accepted_by='[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01"}]')
        for uid, resolution, move in (("7f000012", "rejected", "close-rejected"),
                                      ("7f000013", "cancelled", "close-cancelled")):
            with self.subTest(uid=uid, resolution=resolution):
                before = self.studio.front(uid)
                done = self.studio.close(uid, resolution)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertClosed(uid, done, resolution)
                after = self.studio.front(uid)
                self.assertEqual(after.get("accepted_by"), before.get("accepted_by"))
                self.assertEqual(after.get("owner"), before.get("owner"))
                section = self.studio.sections(uid)[0]
                self.assertEqual((section["move"], section["implied_moves"]), (move, []))

    def test_a_gate_it_cannot_record_refuses(self):
        self.capsule(("    - move_id: accept\n      from: new\n      to: accepted\n      label: Accept\n"
                      "      direction: forward\n      confirm: false\n      resolution: null\n"
                      "      gate: acceptance-record\n",
                      "    - move_id: accept\n      from: new\n      to: accepted\n      label: Accept\n"
                      "      direction: forward\n      confirm: false\n      resolution: null\n"
                      "      gate: board-vote\n"))
        self.studio.task("7f000014", status="new")
        self.refused("7f000014", "'accept'", "'board-vote'", "cannot record")

    def test_the_second_moves_gate_is_checked_too(self):
        self.capsule(("      gate: processor-start\n", "      gate: board-vote\n"))
        self.studio.task("7f000015", status="new")
        self.refused("7f000015", "'start'", "'board-vote'", "cannot record")

    def test_a_principal_only_move_is_never_implied(self):
        self.capsule(("      gate: acceptance-record\n      warning: null\n      principal_only: false\n",
                      "      gate: acceptance-record\n      warning: null\n      principal_only: true\n"))
        self.studio.task("7f000016", status="new")
        self.refused("7f000016", "'accept'", "principal_only")

    def test_two_shortest_chains_refuse(self):
        # accept-also duplicates new -> accepted, so accept then start and accept-also then start
        # are equally short; the parser needs one legacy_default on a doubled target.
        self.add_moves(move_yaml("accept-also", "new", "accepted", legacy_default="true"))
        self.studio.task("7f000017", status="new")
        self.refused("7f000017", "2 shortest ways", "accept -> start", "accept-also -> start")

    def test_a_forward_cycle_terminates(self):
        """parked -> loopa -> loopb -> loopa, with no way to a done close: the search must mark
        what it has seen or it never ends."""
        self.add_states("parked", "loopa", "loopb")
        self.add_moves(move_yaml("park", "parked", "loopa"), move_yaml("spin", "loopa", "loopb"),
                       move_yaml("spin-back", "loopb", "loopa"))
        self.studio.task("7f000018", status="parked")
        tool = self.root / "vault" / "tools" / "tropo-close-task.py"
        try:
            done = subprocess.run([sys.executable, "-B", str(tool), "7f000018", "--resolution",
                                   "done", "--as", "carol"], cwd=self.root, capture_output=True,
                                  text=True, env=_clean_env(), timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("the implied-move search did not end on a machine with a forward cycle")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("declares no move from 'parked'", done.stderr)

    def test_two_done_moves_refuse_by_name(self):
        self.add_moves(move_yaml("close-done-also", "active", "closed", resolution="done",
                                 gate="verifier-and-conditional-approver"))
        self.studio.task("7f000019")
        self.refused("7f000019", "declares 2 moves", "close-done", "close-done-also")


# ---------------------------------------------------------------------------
# The Check 21 gap and A204's ruling (a): a done close completes every live acceptance record,
# the closer's own by every spelling that names it.
# ---------------------------------------------------------------------------

class DoneCloseCompletesEveryAcceptance(_Implied):
    ROWS = ("\n"
            "  - accepted_by_uid: carol\n"                 # the closer, by name
            "    date_accepted: '2026-09-01'\n"
            "  - accepted_by_uid: 'b0b0b0b0'\n"            # another agent, a date YAML reads bare
            "    date_accepted: 2026-09-02\n"
            "    notes: took the tests\n"
            "  - accepted_by_uid: 'a1a1a1a1'\n"            # rejected: not live
            "    date_accepted: '2026-09-03'\n"
            "    date_rejected: '2026-09-04'\n"
            "  - accepted_by_uid: 'a1a1a1a1'\n"            # completed already: not live
            "    date_accepted: '2026-09-05'\n"
            "    date_completed: '2026-09-06'")

    def test_every_live_record_is_completed_and_others_are_named(self):
        self.studio.task("7f000021", accepted_by=self.ROWS)
        done = self.closed("7f000021")
        day = self.studio.front("7f000021")["closed_at"][:10]
        rows = self.rows("7f000021")
        self.assertEqual(len(rows), 4, rows)
        closer, other, rejected, completed = rows
        self.assertEqual(closer, {"accepted_by_uid": "carol", "date_accepted": "2026-09-01",
                                  "date_completed": day})
        # An untouched value keeps the form it was written in: the bare date stays a date.
        self.assertEqual((str(other.get("date_accepted")), other.get("date_completed")),
                         ("2026-09-02", day))
        notes = other.get("notes") or ""
        self.assertTrue(notes.startswith("took the tests Completed by carol's done close"), notes)
        self.assertIn("not this acceptor's own statement", notes)
        self.assertEqual(rejected, {"accepted_by_uid": ALICE, "date_accepted": "2026-09-03",
                                    "date_rejected": "2026-09-04"})
        self.assertEqual(completed, {"accepted_by_uid": ALICE, "date_accepted": "2026-09-05",
                                     "date_completed": "2026-09-06"})
        named = [line for line in done.stderr.splitlines() if "live acceptance record of" in line]
        self.assertEqual(len(named), 1, done.stderr)
        self.assertIn(BOB, named[0])
        self.assertEqual(self.studio.sections("7f000021")[0]["implied_moves"], [])

    def test_one_warning_line_per_other_record(self):
        self.studio.task("7f000022", accepted_by=(
            '[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01"}, '
            '{"accepted_by_uid": "a1a1a1a1", "date_accepted": "2026-09-02"}]'))
        done = self.closed("7f000022")
        named = [line for line in done.stderr.splitlines() if "live acceptance record of" in line]
        self.assertEqual(len(named), 2, done.stderr)
        self.assertIn(BOB, named[0])
        self.assertIn(ALICE, named[1])

    def test_the_closer_by_every_spelling_is_the_closer(self):
        # "Carol" also resolves through the principal resolver; an upper-case agent-root uid is
        # a spelling only the case-folding match recognizes.
        spellings = [CAROL, CAROL_PARTY, CAROL_ROOT, CAROL_ENTRY, "Carol", CAROL_ROOT.upper(), "carol-c7",
                     "carol-c100"]   # a three-digit generation, as every live one is (argus-a204)
        self.studio.task("7f000023", accepted_by="[" + ", ".join(
            f'{{"accepted_by_uid": "{uid}", "date_accepted": "2026-09-01"}}' for uid in spellings) + "]")
        done = self.closed("7f000023")
        rows = self.rows("7f000023")
        self.assertEqual([row.get("accepted_by_uid") for row in rows], spellings)
        for row in rows:
            with self.subTest(spelling=row.get("accepted_by_uid")):
                self.assertTrue(row.get("date_completed"))
                self.assertNotIn("notes", row)
        self.assertNotIn("live acceptance record of", done.stderr)

    def test_another_agent_is_never_the_closer(self):
        others = [BOB_ROOT, "bob-b3", "deadbeef"]
        self.studio.task("7f000024", accepted_by="[" + ", ".join(
            f'{{"accepted_by_uid": "{uid}", "date_accepted": "2026-09-01"}}' for uid in others) + "]")
        done = self.closed("7f000024")
        for row in self.rows("7f000024"):
            with self.subTest(acceptor=row.get("accepted_by_uid")):
                self.assertIn("not this acceptor's own statement", row.get("notes") or "")
        named = [line for line in done.stderr.splitlines() if "live acceptance record of" in line]
        self.assertEqual(len(named), 3, done.stderr)

    def test_a_closer_with_no_principal(self):
        """dave has a door party and no principal (as po has): his record carries the party
        uid, and a record naming him by slug is his own."""
        self.agent("dave", "d0d00001", "d4d4d4d4", "d4d42222")
        self.studio.task("7f000025", status="new")
        self.closed("7f000025", as_="dave")
        self.assertEqual([row.get("accepted_by_uid") for row in self.rows("7f000025")], ["d4d4d4d4"])
        self.studio.task("7f000026",
                         accepted_by='[{"accepted_by_uid": "dave", "date_accepted": "2026-09-01"}]')
        done = self.closed("7f000026", as_="dave")
        self.assertNotIn("notes", self.rows("7f000026")[0])
        self.assertNotIn("live acceptance record of", done.stderr)

    def test_an_all_digit_acceptor_reads_back_as_text(self):
        self.agent("erin", "e0e00001", "e5e51111", "e5e52222", principal="12345678")
        self.studio.task("7f000027", status="new")
        self.closed("7f000027", as_="erin")
        self.assertEqual([row.get("accepted_by_uid") for row in self.rows("7f000027")], ["12345678"])

    def test_a_materialized_processor_list_is_emptied(self):
        self.studio.task("7f000028", processor="['c0c0c0c0']",
                         accepted_by='[{"accepted_by_uid": "c0c0c0c0", "date_accepted": "2026-09-01"}]')
        self.closed("7f000028")
        self.assertEqual(self.studio.front("7f000028").get("processor"), [])

    def test_a_non_list_accepted_by(self):
        """Refused where the close must write a record into it; warned where it only completes."""
        self.studio.task("7f000029", status="new", accepted_by="somebody")
        before = self.studio.bytes("7f000029")
        done = self.studio.close("7f000029", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertUnchanged("7f000029", before, done)
        self.assertIn("not a list of records", done.stderr)
        self.studio.task("7f00002a", accepted_by="somebody")
        done = self.closed("7f00002a")
        self.assertIn("not a list of records; no acceptance record was completed", done.stderr)
        self.assertEqual(self.studio.front("7f00002a").get("accepted_by"), "somebody")


# ---------------------------------------------------------------------------
# The rewrite must read back: every field as the close meant it, every other key as it was, and
# the hand's comments carried.
# ---------------------------------------------------------------------------

class TheRewriteReadsBack(_Implied):
    def test_a_comment_inside_the_block_duplicates_nothing(self):
        self.studio.task("7f000031", accepted_by=(
            "\n  - accepted_by_uid: 'b0b0b0b0'\n    date_accepted: '2026-09-01'\n"
            "# routed on by the requester\n"
            "  - accepted_by_uid: 'a1a1a1a1'\n    date_accepted: '2026-09-03'"))
        self.closed("7f000031")
        rows = self.rows("7f000031")
        self.assertEqual([row.get("accepted_by_uid") for row in rows], [BOB, ALICE], rows)
        self.assertTrue(all(row.get("date_completed") for row in rows), rows)
        self.assertIn("# routed on by the requester", self.studio.path("7f000031").read_text())

    def test_a_multi_line_flow_list_is_rewritten_readably(self):
        self.studio.task("7f000032", accepted_by=(
            "[\n  {accepted_by_uid: 'c0c0c0c0', date_accepted: '2026-09-01'}\n]"))
        self.closed("7f000032")
        rows = self.rows("7f000032")
        self.assertEqual([(row.get("accepted_by_uid"), bool(row.get("date_completed"))) for row in rows],
                         [(CAROL, True)])

    def test_a_scalar_row_beside_a_bare_date_closes(self):
        self.studio.task("7f000033", accepted_by=(
            "\n  - '7c017d1f'\n  - accepted_by_uid: 'b0b0b0b0'\n    date_accepted: 2026-09-02"))
        done = self.closed("7f000033")
        self.assertNotIn("Traceback", done.stderr)
        rows = self.rows("7f000033")
        self.assertEqual(rows[0], "7c017d1f")
        self.assertTrue(rows[1].get("date_completed"), rows)

    def test_a_mixed_list_rendered_whole_stays_a_block_list(self):
        """With the row-by-row rewrite set aside, a list of a scalar and a record is still
        written as a block list, its bare date read back as the date it was."""
        self.studio.task("7f000037", accepted_by=(
            "\n  - '7c017d1f'\n  - accepted_by_uid: 'b0b0b0b0'\n    date_accepted: 2026-09-02"))
        done = self.run_patched(
            "m._accepted_by_lines = lambda rows, entry: None",
            "7f000037", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        text = self.studio.path("7f000037").read_text(encoding="utf-8")
        self.assertIn('\naccepted_by:\n  - "7c017d1f"\n  - accepted_by_uid: "b0b0b0b0"\n', text)
        self.assertEqual(str(self.rows("7f000037")[1].get("date_accepted")), "2026-09-02")

    def test_hand_comments_on_rows_survive(self):
        self.studio.task("7f000034", accepted_by=(
            "\n  - accepted_by_uid: 'b0b0b0b0'   # bob, took the tests\n"
            "    date_accepted: '2026-09-01'\n"
            "  - accepted_by_uid: 'a1a1a1a1'   # alice, declined\n"
            "    date_accepted: '2026-09-01'\n    date_rejected: '2026-09-02'"))
        self.closed("7f000034")
        text = self.studio.path("7f000034").read_text(encoding="utf-8")
        self.assertIn("# bob, took the tests", text)
        self.assertIn("# alice, declined", text)
        self.assertTrue(self.rows("7f000034")[0].get("date_completed"))

    def test_a_rewrite_that_does_not_read_back_refuses(self):
        self.studio.task("7f000035")
        before = self.studio.bytes("7f000035")
        done = self.run_patched(
            "real = m._field_lines\n"
            "m._field_lines = lambda key, value: (['evidence: [unclosed'] if key == 'evidence'\n"
            "                                     else real(key, value))",
            "7f000035", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, f"{done.stdout}\n{done.stderr}")
        self.assertUnchanged("7f000035", before, done)
        self.assertIn("does not read back", done.stderr)

    def test_a_row_edit_that_does_not_read_back_is_rendered_whole(self):
        self.studio.task("7f000036",
                         accepted_by='[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01"}]')
        done = self.run_patched(
            "m._accepted_by_lines = lambda rows, entry: list(entry)",   # the old rows, unedited
            "7f000036", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        self.assertTrue(self.rows("7f000036")[0].get("date_completed"))


# ---------------------------------------------------------------------------
# Review round 2 (workflow wf_07348530-4c3, sa.skeptic 232): one test per mutation a non-author
# found green at d5a2af2a0, per gap the replay of round 1's findings left open, and per
# regression the write-layer lens found. Each names the case it kills.
# ---------------------------------------------------------------------------

class ReviewRoundTwoCases(_Implied):
    def test_a_bare_block_key_line_keeps_its_rows(self):
        """c1: 340 real records write `accepted_by:` with nothing after the colon."""
        self.raw_task("7f000051", "status: active\nowner: alice\naccepted_by:\n"
                      "  - accepted_by_uid: 'b0b0b0b0'   # bob\n    date_accepted: '2026-09-01'\n")
        self.closed("7f000051")
        rows = self.rows("7f000051")
        self.assertEqual([(row.get("accepted_by_uid"), bool(row.get("date_completed"))) for row in rows],
                         [(BOB, True)], rows)
        text = self.studio.path("7f000051").read_text(encoding="utf-8")
        self.assertIn("# bob", text)
        self.assertEqual(text.count("\naccepted_by:"), 1, text)   # never a second, stale copy

    def test_a_rewrite_that_writes_a_key_twice_refuses(self):
        """Round 3: YAML reads the last of two keys, so read_back counts them from the tree."""
        self.studio.task("7f000067")
        before = self.studio.bytes("7f000067")
        done = self.run_patched(
            "real = m.rewrite_front_matter\n"
            "m.rewrite_front_matter = lambda lines, fields, rows_verbatim=True: (\n"
            "    ['status: active'] + real(lines, fields, rows_verbatim))",
            "7f000067", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, f"{done.stdout}\n{done.stderr}")
        self.assertUnchanged("7f000067", before, done)
        self.assertIn("status would be written more than once", done.stderr)

    def test_a_closer_with_no_principal_never_owns_an_unresolvable_record(self):
        """c2: dave has no principal; a record naming no principal is not his by that route."""
        self.agent("dave", "d0d00001", "d4d4d4d4", "d4d42222")
        self.studio.task("7f000052",
                         accepted_by='[{"accepted_by_uid": "deadbeef", "date_accepted": "2026-09-01"}]')
        self.closed("7f000052", as_="dave")
        self.assertIn("not this acceptor's own statement", self.rows("7f000052")[0].get("notes") or "")

    def test_an_agent_entry_whose_root_sits_deep(self):
        """c4: in real entries agent_root_uid sits 385 to 815 bytes in."""
        self.agent("frank", "f0f00001", "f5f51111", "f5f52222", principal="f5f5f5f5",
                   padding=f"title: {'x' * 900}\n")
        self.studio.task("7f000053",
                         accepted_by='[{"accepted_by_uid": "f5f52222", "date_accepted": "2026-09-01"}]')
        done = self.closed("7f000053", as_="frank")
        self.assertNotIn("notes", self.rows("7f000053")[0])
        self.assertNotIn("live acceptance record of", done.stderr)

    def test_the_closers_own_rejected_record_is_not_a_processor(self):
        """c5: a record of the closer's that is not live cannot be the implied start's processor."""
        self.studio.task("7f000054", status="accepted", accepted_by=(
            '[{"accepted_by_uid": "c0c0c0c0", "date_accepted": "2026-09-01", '
            '"date_rejected": "2026-09-02"}]'))
        self.closed("7f000054")
        rows = self.rows("7f000054")
        self.assertEqual(len(rows), 2, rows)
        self.assertIn("no live acceptance record was its processor", rows[1].get("notes") or "")

    def test_a_row_never_accepted_is_left_alone(self):
        """c6: a processor is a record with date_accepted set (capsule :224)."""
        self.studio.task("7f000055", accepted_by=(
            '[{"accepted_by_uid": "b0b0b0b0"}, '
            '{"accepted_by_uid": "c0c0c0c0", "date_accepted": "2026-09-01"}]'))
        self.closed("7f000055")
        self.assertEqual(self.rows("7f000055")[0], {"accepted_by_uid": BOB})

    def test_a_principal_only_start_is_never_implied(self):
        """c7: the principal_only check reads every implied move, not the first."""
        self.capsule(("      gate: processor-start\n      warning: null\n      principal_only: false\n",
                      "      gate: processor-start\n      warning: null\n      principal_only: true\n"))
        self.studio.task("7f000056", status="new")
        before = self.studio.bytes("7f000056")
        done = self.studio.close("7f000056", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertUnchanged("7f000056", before, done)
        self.assertIn("'start'", done.stderr)
        self.assertIn("principal_only", done.stderr)

    def test_column_0_rows_keep_their_form(self):
        """c8: 59 real records keep their rows at column 0."""
        self.raw_task("7f000057", "status: active\nowner: alice\naccepted_by:\n"
                      "- accepted_by_uid: c0c0c0c0   # carol took it\n  date_accepted: 2026-09-01\n"
                      "- accepted_by_uid: a1a1a1a1   # alice declined\n  date_accepted: 2026-09-01\n"
                      "  date_rejected: 2026-09-02\n")
        self.closed("7f000057")
        text = self.studio.path("7f000057").read_text(encoding="utf-8")
        for kept in ("- accepted_by_uid: c0c0c0c0   # carol took it\n",
                     "- accepted_by_uid: a1a1a1a1   # alice declined\n"):
            self.assertIn(kept, text)
        self.assertTrue(self.rows("7f000057")[0].get("date_completed"))

    def test_a_new_row_keeps_the_comments_of_the_rows_before_it(self):
        """c9: appending the closer's record does not re-render the rows already there."""
        self.raw_task("7f000058", "status: new\naccepted_by:\n"
                      "  - accepted_by_uid: 'b0b0b0b0'   # bob, declined\n"
                      "    date_accepted: '2026-09-01'\n    date_rejected: '2026-09-02'\n")
        self.closed("7f000058")
        self.assertIn("# bob, declined", self.studio.path("7f000058").read_text(encoding="utf-8"))
        self.assertEqual([row.get("accepted_by_uid") for row in self.rows("7f000058")], [BOB, CAROL])

    def test_a_stale_processor_list_is_emptied_with_nothing_live(self):
        """c10: a done close leaves no processor, whether or not a record was live."""
        self.studio.task("7f000059", status="accepted", processor="['b0b0b0b0']", accepted_by=(
            '[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01", '
            '"date_completed": "2026-09-02"}]'))
        self.closed("7f000059")
        self.assertEqual(self.studio.front("7f000059").get("processor"), [])

    def test_a_blank_line_inside_the_block(self):
        """c11: a blank line between rows does not split the entry."""
        self.raw_task("7f00005a", "status: active\nowner: alice\naccepted_by:\n"
                      "  - accepted_by_uid: 'b0b0b0b0'\n    date_accepted: '2026-09-01'\n\n"
                      "  - accepted_by_uid: 'a1a1a1a1'\n    date_accepted: '2026-09-02'\n")
        self.closed("7f00005a")
        rows = self.rows("7f00005a")
        self.assertEqual([(row.get("accepted_by_uid"), bool(row.get("date_completed"))) for row in rows],
                         [(BOB, True), (ALICE, True)], rows)

    def test_a_multi_line_notes_row_costs_no_other_comment(self):
        """c12: a notes value past its own line is rendered whole, alone."""
        self.raw_task("7f00005b", "status: active\nowner: alice\naccepted_by:\n"
                      "  - accepted_by_uid: 'b0b0b0b0'\n    date_accepted: '2026-09-01'\n"
                      "    notes: >\n      took the\n      tests\n"
                      "  - accepted_by_uid: 'a1a1a1a1'   # alice, declined\n"
                      "    date_accepted: '2026-09-01'\n    date_rejected: '2026-09-02'\n")
        self.closed("7f00005b")
        self.assertIn("# alice, declined", self.studio.path("7f00005b").read_text(encoding="utf-8"))
        bob = self.rows("7f00005b")[0]
        self.assertTrue(bob.get("date_completed"))
        self.assertIn("not this acceptor's own statement", bob.get("notes") or "")

    def test_an_unrelated_key_damaged_by_the_rewrite_refuses(self):
        """c13: read_back checks every key, not only the close's own fields."""
        self.studio.task("7f00005c")
        before = self.studio.bytes("7f00005c")
        done = self.run_patched(
            "real = m.rewrite_front_matter\n"
            "m.rewrite_front_matter = lambda lines, fields, rows_verbatim=True: [\n"
            "    line for line in real(lines, fields, rows_verbatim) if not line.startswith('title:')]",
            "7f00005c", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, f"{done.stdout}\n{done.stderr}")
        self.assertUnchanged("7f00005c", before, done)
        self.assertIn("title reads back", done.stderr)

    def test_the_whole_render_fallback_is_checked_too(self):
        """c14: when the row-by-row rewrite and the whole render both fail, nothing is written."""
        self.studio.task("7f00005d",
                         accepted_by='[{"accepted_by_uid": "b0b0b0b0", "date_accepted": "2026-09-01"}]')
        before = self.studio.bytes("7f00005d")
        done = self.run_patched(
            "m._accepted_by_lines = lambda rows, entry: list(entry)\n"
            "m._row_lines = lambda row, indent='  ': [indent + '- {}']",
            "7f00005d", "--resolution", "done", "--as", "carol", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, f"{done.stdout}\n{done.stderr}")
        self.assertUnchanged("7f00005d", before, done)
        self.assertIn("does not read back", done.stderr)

    def test_a_non_list_accepted_by_at_accepted_refuses(self):
        """Replay of c18: the implied start cannot read a processor out of a non-list."""
        self.studio.task("7f00005e", status="accepted", accepted_by="somebody")
        before = self.studio.bytes("7f00005e")
        done = self.studio.close("7f00005e", "done", "--verifier", "bob")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertUnchanged("7f00005e", before, done)
        self.assertIn("implied start cannot read or write", done.stderr)

    def test_the_closer_named_in_another_case_is_the_closer(self):
        """Replay of c20: the door resolves --as Carol to carol, so her agent-root is hers."""
        self.studio.task("7f00005f",
                         accepted_by=f'[{{"accepted_by_uid": "{CAROL_ROOT}", "date_accepted": "2026-09-01"}}]')
        done = self.closed("7f00005f", as_="Carol")
        self.assertNotIn("notes", self.rows("7f00005f")[0])
        self.assertNotIn("live acceptance record of", done.stderr)

    def test_an_unusual_top_level_key_survives_a_close(self):
        """n1: a dotted, a quoted and a digit-led key are keys, not lines of the entry above."""
        for uid, resolution in (("7f000061", "cancelled"), ("7f000062", "done")):
            with self.subTest(resolution=resolution):
                # Each unusual key follows a written one (status, modified, evidence): round 4, n7.
                self.raw_task(uid, "status: active\n\"x-ref\": abc\nowner: alice\n"
                              "modified: '2026-09-01'\ntropo.version: 2\nevidence: []\n2fa: false\n")
                done = self.studio.close(uid, resolution, "--verifier", "bob")
                self.assertEqual(done.returncode, 0, done.stderr)
                front = self.studio.front(uid)
                self.assertEqual((front.get("tropo.version"), front.get("x-ref"), front.get("2fa")),
                                 (2, "abc", False))

    def test_a_nan_value_elsewhere_does_not_refuse(self):
        """n2: an untouched .nan reads back as itself."""
        self.raw_task("7f000063", "status: active\nowner: alice\nscore: .nan\n")
        self.closed("7f000063")

    def test_a_duplicated_written_key_is_named(self):
        """n3: a record carrying status twice is refused, and the refusal says so."""
        self.raw_task("7f000064", "status: active\nowner: alice\nstatus: active\n")
        before = self.studio.bytes("7f000064")
        done = self.studio.close("7f000064", "cancelled")
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertUnchanged("7f000064", before, done)
        self.assertIn("status more than once", done.stderr)

    def test_a_new_row_goes_before_the_next_keys_comment(self):
        """n4: the closer's record is not filed under the comment that heads the next key."""
        self.raw_task("7f000065", "status: new\naccepted_by:\n"
                      "  - accepted_by_uid: 'b0b0b0b0'\n    date_accepted: '2026-09-01'\n"
                      "    date_completed: '2026-09-02'\n\n# -- closure fields (hand-kept) --\n"
                      "verifier: null\n")
        self.closed("7f000065")
        text = self.studio.path("7f000065").read_text(encoding="utf-8")
        # Round 4, c3: assert both are there first, so a dropped comment fails, never errors.
        self.assertIn("# -- closure fields (hand-kept) --", text)
        self.assertIn("accepted_by_uid: \"c0c0c0c0\"", text)
        self.assertLess(text.index("accepted_by_uid: \"c0c0c0c0\""),
                        text.index("# -- closure fields (hand-kept) --"))

    def test_a_replaced_block_scalar_leaves_no_fragment(self):
        """n5: a '#' line inside a replaced block scalar is its text, not a comment to carry."""
        self.raw_task("7f000066", "status: active\nowner: alice\n"
                      "evidence: |\n  # Receipts\n  run 1 green\n")
        self.closed("7f000066", "--evidence", "e1")
        self.assertNotIn("# Receipts", self.studio.path("7f000066").read_text(encoding="utf-8"))
        self.assertEqual(self.studio.front("7f000066").get("evidence"), ["e1"])

    def test_help_names_when_the_closer_is_recorded(self):
        """Replay of c5, c9, c21: --help states the condition, never that the closer is always
        recorded."""
        done = self.studio.run("tropo-close-task.py", "--help")
        self.assertEqual(done.returncode, 0, done.stderr)
        words = " ".join(done.stdout.split())
        self.assertIn("no live acceptance record can be the implied start's processor", words)
        self.assertIn("from accepted with no live acceptor", words)
        self.assertIn("the closer is never recorded twice", words)                  # round 4, n1
        self.assertIn("The implied accept also sets owner when the task has none", words)   # n5

    def test_the_events_capsule_states_the_same_condition(self):
        """Round 4, c2/c4: the capsule's tropo.task.closed prose and --help say one thing."""
        capsule = TOOLS.parent / "capsules" / "tropo-events.capsule.md"
        words = " ".join(capsule.read_text(encoding="utf-8").split())
        self.assertIn("no live acceptance record can be the implied start's processor, unless the "
                      "closer already holds a live one", words)
        self.assertNotIn("in the same one write, with the closer recorded as the acceptor", words)

    def test_a_stale_processor_list_is_emptied_from_active_too(self):
        """Round 4, c1: from active with nothing live and nothing appended, the list still empties
        (round 2's `if changed and` guard kept it)."""
        self.studio.task("7f000068", processor="['b0b0b0b0']")
        self.closed("7f000068")
        self.assertEqual(self.studio.front("7f000068").get("processor"), [])

    def test_a_hand_comment_after_a_written_key_survives(self):
        """Round 4, c5: a column-0 comment after status, a written key, is carried."""
        self.raw_task("7f000069", "status: active\n# status is set by the close tool\nowner: alice\n")
        self.closed("7f000069")
        self.assertIn("# status is set by the close tool",
                      self.studio.path("7f000069").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Check 22 compares the approver with the executors the close writes.
# ---------------------------------------------------------------------------

class Check22SeesTheImpliedAcceptor(_Implied):
    def check_22(self, uid: str) -> list:
        done = self.studio.close(uid, "done", "--verifier", "bob", "--approver", "carol")
        self.assertEqual(done.returncode, 0, done.stderr)
        return [line for line in done.stderr.splitlines() if "Check 22" in line]

    def test_the_implied_acceptor_is_an_executor(self):
        self.studio.task("7f000041", status="new", owner="bob", approval_required="true")
        lines = self.check_22("7f000041")
        self.assertTrue(any("accepted_by_uid" in line and CAROL in line for line in lines), lines)

    def test_the_materialized_owner_is_an_executor(self):
        self.studio.task("7f000042", status="new", owner=None, approval_required="true")
        lines = self.check_22("7f000042")
        self.assertTrue(any("the owner 'carol'" in line for line in lines), lines)


if __name__ == "__main__":
    unittest.main()
