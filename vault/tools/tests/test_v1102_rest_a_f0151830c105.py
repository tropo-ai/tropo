"""v1.102 C1/C2-rest A (readers) — dev-spec f0151830c105, test-spec f0155770c6b1.

A decision rides its row change as a judgment, a finished row keeps its reason, one join reads
a scope, and a record shows the rows that point at it. One class per acceptance criterion (AC8
has three). Each control is a named mutation in tests/mutate_v1102_rest_a_f0151830c105.py.

Fixtures (dev-spec item 11): the first slice's SurrogateStudio for AC1-AC7, with gestures through
its copied tropo-list.py as a subprocess and AC5's boot legs in process; the first slice's
two-clone fixture for AC8's paths and AC9; test_orient_adoption's BootFixture for AC8's
withholding. In every fixture GIT_* is scrubbed, cwd pinned, vault/tools on the path.

    cd vault/tools && python3 -m unittest tests.test_v1102_rest_a_f0151830c105 -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
for _entry in (str(TOOLS), str(ROOT)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from lib import list_rows, work_activity  # noqa: E402

try:
    from .test_v1102_slice_f015ead18727 import (DEP, ENTITY, INBOX, LIST, PLAN, PROJECT, TASK,
                                                SurrogateStudio, _front)
    from .test_customer_event_bus import _clean_env
except ImportError:
    from test_v1102_slice_f015ead18727 import (DEP, ENTITY, INBOX, LIST, PLAN, PROJECT, TASK,  # noqa: F401
                                               SurrogateStudio, _front)
    from test_customer_event_bus import _clean_env

#: The list template as shipped: every template-minted list keeps its commented
#: `# list_kind: working` line, which is never a kind (dev-spec item 8b).
LIST_TEMPLATE = TOOLS.parent / "capsules" / "templates" / "list.template.md"


def template_list(root: Path, uid: str, owner: str, *, working: bool = False,
                  scope: str | None = None, title: str | None = None) -> Path:
    """A list wrapper written from list.template.md, as `tropo-list new` mints one, and its
    empty data file. `working` adds a real `list_kind: working` line beside the template's
    commented one; `scope` replaces the template's extraction_scope. Returns the data path."""
    text = LIST_TEMPLATE.read_text(encoding="utf-8")
    replacements = {
        "<<MINT:uid>>": uid, "<<MINT:title>>": title or f"list {uid}",
        "<<MINT:date>>": "2026-09-28", "<<MINT:author>>": owner, "<<MINT:activation_uid>>": "null",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("owner:"):
            lines[index] = f"owner: {owner}"
        elif line.startswith("data_path:"):
            lines[index] = f"data_path: vault/lists/{uid}.jsonl"
        elif scope and line.startswith("extraction_scope:"):
            lines[index] = f"extraction_scope: {scope}"
        elif working and line.startswith("list_order:"):
            lines[index] = line + "\nlist_kind: working"
    text = "\n".join(lines)
    assert "# list_kind: working" in text, "fixture premise: the template's commented kind line is kept"
    (root / "vault" / "files" / f"{uid}.md").write_text(text, encoding="utf-8")
    data = root / "vault" / "lists" / f"{uid}.jsonl"
    data.parent.mkdir(parents=True, exist_ok=True)
    data.write_text("", encoding="utf-8")
    return data


def stream_lines(root: Path) -> list:
    """Every event line on a Studio's bus, parsed, in file order: a delta over these sees an
    event whatever it carries, where a count by change id cannot see one that carries none."""
    out = []
    streams = Path(root) / "vault" / "events" / "streams"
    for path in sorted(streams.glob("*.jsonl")) if streams.is_dir() else []:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                out.append(json.loads(line))
    return out


def new_events(before: list, after: list) -> list:
    keys = {json.dumps(event, sort_keys=True) for event in before}
    return [event for event in after if json.dumps(event, sort_keys=True) not in keys]


# =============================== AC1-AC6 (talos-t98) ===============================

#: A second agent's working list (bob's), a shared queue (metis's, non-working), and a working
#: list with no owner, beside the slice's LIST (alice's).
LIST_B = "11570002"
QUEUE = "11570003"
OWNERLESS = "11570004"


class _Rest(unittest.TestCase):
    """The slice's SurrogateStudio, alice's working list LIST with row r1 on TASK."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v1102-rest-a-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = SurrogateStudio(self.tmp)
        self.root = self.studio.root
        self.studio.working_list(LIST, owner="alice")
        self.ok(self.tl("add", LIST, "--record", TASK, "--text", "N1", "--as", "alice"))

    # --- gestures and reads -------------------------------------------------------------
    def tl(self, *args, env=None):
        return self.studio.tl(*args, env=env)

    def ok(self, done, code=0):
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done

    def row(self, item="r1", uid=LIST) -> dict:
        return next(r for r in list_rows.read_rows(self.data(uid)) if r["item_id"] == item)

    def data(self, uid=LIST) -> Path:
        return self.root / "vault" / "lists" / f"{uid}.jsonl"

    def events(self) -> list:
        return stream_lines(self.root)

    def delta(self, gesture) -> tuple:
        """(the gesture's result, the events it added to the bus)."""
        before = self.events()
        done = gesture()
        return done, new_events(before, self.events())

    def position(self, agent="alice", item="r1") -> dict:
        return next(r for r in list_rows.open_position(self.root, agent)["rows"] if r["item_id"] == item)

    def door_away(self):
        """Fail every emit until the returned undo is called (the slice's technique)."""
        door = self.root / "vault" / "tools" / "tropo-emit-event.py"
        away = door.with_suffix(".away")
        door.rename(away)
        return lambda: away.rename(door)

    def second_list(self, uid=LIST_B, owner="bob", record=TASK):
        self.studio.working_list(uid, owner=owner)
        self.ok(self.tl("add", uid, "--record", record, "--text", "B1", "--as", owner))

    def make_current(self, uid=LIST, item="r1", agent="alice", text="current"):
        """Pass the basis the agent read, so the row's basis_state can read current."""
        token = self.position(agent, item)["basis_now"]
        self.ok(self.tl("set", uid, item, "--field", f"item_text={text}", "--basis", token, "--as", agent))
        self.assertEqual(self.position(agent, item)["basis_state"], "current",
                         "fixture premise: the row reads current after passing what it read")


# ---------------------------------------------------------------------------
# AC1 — a decision rides its row change.
# ---------------------------------------------------------------------------

class DecisionRidesTheRowChange(_Rest):

    def test_one_event_carries_the_decision(self):
        """Exactly ONE new event on the whole bus, the row change, carrying the decision and a
        headline that names the gesture, the item, the changed fields and the call, never the
        list or a value (lock review 220, finding 1)."""
        done, added = self.delta(lambda: self.tl(
            "set", LIST, "r1", "--field", "item_status=waiting", "--decision", "defer until C6 lands",
            "--reason", "C4 builds on C6's merge", "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 1, [e.get("type") for e in added])
        event = added[0]
        self.assertEqual(event["type"], "tropo.list.row_changed")
        data = event["data"]
        self.assertEqual(data["change_id"], self.row()["item_change_id"])
        # .get throughout: a mechanism's key going missing must fail BY ASSERTION, not KeyError.
        self.assertEqual(data.get("decision"), {"call": "defer until C6 lands",
                                                "reason": "C4 builds on C6's merge", "made_by": "alice"})
        self.assertEqual(data.get("headline"), "set r1: item_status; decision: defer until C6 lands")
        self.assertNotIn(LIST, data["headline"])
        self.assertNotIn("waiting", data["headline"])

    def test_a_gesture_without_a_decision_carries_a_headline_and_no_decision(self):
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--field", "item_text=N2",
                                                 "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 1)
        self.assertNotIn("decision", added[0]["data"])
        self.assertEqual(added[0]["data"].get("headline"), "set r1: item_text")

    def assert_refused(self, uid, flag, *args, env=None, also=()):
        before = self.data(uid).read_bytes()
        done = self.tl(*args, env=env)
        self.assertNotEqual(done.returncode, 0, f"{args} was accepted:\n{done.stdout}{done.stderr}")
        said = done.stdout + done.stderr
        self.assertIn(flag, said)
        for word in also:
            self.assertIn(word, said)
        self.assertEqual(self.data(uid).read_bytes(), before, f"{args} changed the list file")

    def test_usage_errors_change_no_file(self):
        self.ok(self.tl("add", LIST, "--text", "a row that names no record", "--as", "alice"))
        self.assert_refused(LIST, "item_record", "set", LIST, "r2", "--field", "item_text=x",
                            "--decision", "c", "--reason", "r", "--as", "alice", also=("--decision",))
        self.assert_refused(LIST, "--reason", "set", LIST, "r1", "--decision", "c", "--as", "alice")
        self.assert_refused(LIST, "--reason", "set", LIST, "r1", "--decision", "c", "--reason",
                            "two\nlines", "--as", "alice")
        for gesture in (("set", LIST, "r1", "--field", "item_text=x"), ("rank", LIST, "r1", "--to", "1"),
                        ("add", LIST, "--text", "t", "--record", TASK)):
            self.assert_refused(LIST, "--reason", *gesture, "--reason", "why", "--as", "alice",
                                also=("--decision",))
        # A shared queue, written from the template as the build queue f015a8c0fecb was:
        # its commented `# list_kind: working` line is not a kind.
        template_list(self.root, QUEUE, "metis")
        self.ok(self.tl("add", QUEUE, "--record", TASK, "--text", "Q1", "--as", "metis"))
        self.assert_refused(QUEUE, "--decision", "set", QUEUE, "r1", "--field", "item_text=x",
                            "--decision", "c", "--reason", "r", "--as", "bob",
                            also=("list_kind", "tropo-judgement.py decision"))
        # No --as, no TROPO_AGENT and no owner: a decision with no maker.
        self.studio.working_list(OWNERLESS, owner=None)
        self.ok(self.tl("add", OWNERLESS, "--record", TASK, "--text", "O1", "--as", "carol"))
        env = {k: v for k, v in _clean_env().items() if k != "TROPO_AGENT"}
        self.assert_refused(OWNERLESS, "--as", "set", OWNERLESS, "r1", "--field", "item_text=x",
                            "--decision", "c", "--reason", "r", env=env)

    def test_owner_warning_only_on_working_lists(self):
        done = self.ok(self.tl("set", LIST, "r1", "--field", "item_text=x", "--as", "bob"))
        self.assertIn("WARN: bob is changing a row on alice's working list", done.stderr)
        env = {**_clean_env(), "TROPO_AGENT": "bob"}
        done = self.ok(self.tl("set", LIST, "r1", "--field", "item_text=y", env=env))
        self.assertIn("WARN: bob is changing a row on alice's working list", done.stderr)
        done = self.ok(self.tl("set", LIST, "r1", "--field", "item_text=z", "--as", "alice"))
        self.assertNotIn("is changing a row on", done.stderr)
        template_list(self.root, QUEUE, "metis")
        self.ok(self.tl("add", QUEUE, "--record", TASK, "--text", "Q1", "--as", "metis"))
        done = self.ok(self.tl("set", QUEUE, "r1", "--field", "item_text=x", "--as", "bob"))
        self.assertNotIn("is changing a row on", done.stderr, "a shared queue never warns about its owner")

    def test_prepared_update_warning_names_the_decision_maker(self):
        self.second_list()
        read = self.position("bob")["basis_now"]
        self.ok(self.tl("set", LIST, "r1", "--decision", "defer", "--reason", "C6 first", "--as", "alice"))
        done = self.ok(self.tl("set", LIST_B, "r1", "--field", "item_text=B2", "--basis", read, "--as", "bob"))
        self.assertIn("no longer current", done.stderr)
        judgment = [line for line in done.stderr.splitlines() if line.strip().startswith("judgment:")]
        self.assertEqual(len(judgment), 1, done.stderr)
        self.assertIn("tropo.list.row_changed", judgment[0])
        self.assertIn(" by alice at ", judgment[0])
        self.assertNotIn("/agents/", judgment[0])


# ---------------------------------------------------------------------------
# AC2 — a folded decision is a judgment in basis scope; an ordinary change is not; a decision
# never stales its own row.
# ---------------------------------------------------------------------------

class FoldedDecisionIsAJudgment(_Rest):

    def setUp(self):
        super().setUp()
        self.second_list()
        self.make_current(LIST_B, agent="bob")

    def test_decision_marks_the_other_row_stale(self):
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--decision", "defer",
                                                 "--reason", "C6 first", "--as", "alice"))
        self.ok(done)
        from lib import event_identity
        decision_event = event_identity.immutable_event_uid(added[0])
        b = self.position("bob")
        self.assertEqual(b["basis_state"], "stale", b)
        self.assertTrue(any(decision_event in change for change in b["basis_changes"]), b["basis_changes"])

    def test_ordinary_change_is_not_a_judgment(self):
        self.ok(self.tl("set", LIST, "r1", "--field", "item_text=N2", "--as", "alice"))
        b = self.position("bob")
        self.assertEqual(b["basis_state"], "current", b)
        self.assertEqual(list_rows.parse_basis(b["basis_now"])[1]["judgment"], "none")

    def test_decision_does_not_stale_its_own_row(self):
        self.make_current()
        read = self.position()["basis_now"]
        self.ok(self.tl("set", LIST, "r1", "--field", "item_status=waiting", "--decision", "defer",
                        "--reason", "C6 first", "--basis", read, "--as", "alice"))
        self.assertEqual(self.position()["basis_state"], "current", "the row's own decision staled it")
        # A LATER ordinary change rewrites item_change_id; the rule must still hold.
        read = self.position()["basis_now"]
        done = self.ok(self.tl("set", LIST, "r1", "--field", "item_text=after", "--basis", read,
                               "--as", "alice"))
        self.assertNotIn("no longer current", done.stderr, "a gesture warned against its own decision")
        self.assertEqual(self.position()["basis_state"], "current",
                         "the row's own decision staled it after a later change")

    def test_own_row_holds_through_a_list_prefix(self):
        # A part of LIST that no other wrapper here carries: LIST[:7] also matched LIST_B,
        # so the prefix reached LIST by glob order alone (sa.skeptic 223, note 2).
        prefix = LIST[2:]
        wrappers = sorted((self.root / "vault" / "files").glob(f"*{prefix}*.md"))
        self.assertEqual([w.stem for w in wrappers], [LIST],
                         "fixture premise: the typed part names exactly one wrapper, LIST's")
        token = self.position()["basis_now"]
        self.ok(self.tl("set", prefix, "r1", "--field", "item_text=p1", "--basis", token, "--as", "alice"))
        read = self.position()["basis_now"]
        done, added = self.delta(lambda: self.tl("set", prefix, "r1", "--decision", "defer",
                                                 "--reason", "C6 first", "--basis", read, "--as", "alice"))
        self.ok(done)
        self.assertEqual(added[0]["data"]["list"], LIST, "the event names the list as typed")
        self.assertEqual(self.position()["basis_state"], "current",
                         "gestured through a prefix, the row's own decision staled it")

    def test_duplicate_item_id_is_refused(self):
        before = self.data().read_bytes()
        done = self.tl("add", LIST, "--item-id", "r1", "--text", "a second r1", "--as", "alice")
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("--item-id", done.stdout + done.stderr)
        self.assertIn("r1", done.stdout + done.stderr)
        self.assertEqual(self.data().read_bytes(), before)


# ---------------------------------------------------------------------------
# AC3 — a decision is never lost and never back-dated.
# ---------------------------------------------------------------------------

class DecisionIsNeverLost(_Rest):

    def test_decision_on_an_unchanged_row_is_recorded(self):
        before_change = self.row()["item_change_id"]
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--decision", "hold",
                                                 "--reason", "wait for C6", "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 1, done.stdout)
        self.assertEqual((added[0]["data"].get("decision") or {}).get("call"), "hold")
        self.assertNotEqual(self.row()["item_change_id"], before_change,
                            "a decision is part of the change identity")

    def test_resend_carries_the_decision(self):
        undo = self.door_away()
        lost = self.tl("set", LIST, "r1", "--field", "item_text=x", "--decision", "hold",
                       "--reason", "wait", "--as", "alice")
        undo()
        self.ok(lost, 3)
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["data"]["change_id"], self.row()["item_change_id"])
        self.assertEqual(added[0]["data"].get("decision"), {"call": "hold", "reason": "wait", "made_by": "alice"})

    def test_resend_carries_the_headline(self):
        undo = self.door_away()
        lost = self.tl("done", LIST, "r1", "--reason", "landed 9879dc244", "--as", "alice")
        undo()
        self.ok(lost, 3)
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 1)
        self.assertEqual(added[0]["data"].get("headline"), "done r1: item_close_reason, item_status")

    def test_decision_is_never_back_dated(self):
        undo = self.door_away()
        lost = self.tl("set", LIST, "r1", "--field", "item_text=x", "--as", "alice")
        undo()
        self.ok(lost, 3)
        pending, pending_at = self.row()["item_change_id"], self.row()["item_changed_at"]
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--field", "item_status=waiting",
                                                 "--decision", "defer", "--reason", "C6 first",
                                                 "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 2, [e["data"].get("change_id") for e in added])
        by_change = {e["data"]["change_id"]: e for e in added}
        self.assertIn(pending, by_change, "the unrecorded change was not re-sent first")
        self.assertNotIn("decision", by_change[pending]["data"], "the decision rode the old change")
        self.assertEqual(by_change[pending]["data"]["changed_at"], pending_at)
        own = next(e for e in added if e["data"]["change_id"] != pending)
        self.assertEqual((own["data"].get("decision") or {}).get("call"), "defer")
        self.assertGreater(own["data"]["changed_at"], pending_at)

    def test_failed_pending_resend_changes_nothing(self):
        undo = self.door_away()
        try:
            self.ok(self.tl("set", LIST, "r1", "--field", "item_text=x", "--decision", "hold",
                            "--reason", "wait", "--as", "alice"), 3)
            for gesture in (("set", LIST, "r1", "--field", "item_status=waiting", "--decision", "other",
                             "--reason", "why", "--as", "alice"),
                            ("set", LIST, "r1", "--field", "item_text=y", "--as", "alice")):
                before = self.data().read_bytes()
                done = self.tl(*gesture)
                self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
                self.assertEqual(self.data().read_bytes(), before,
                                 f"{gesture} wrote over an unrecorded decision")
        finally:
            undo()

    def test_failed_resend_of_an_ordinary_change_supersedes_it(self):
        undo = self.door_away()
        lost = self.tl("set", LIST, "r1", "--field", "item_text=x", "--as", "alice")
        undo()
        self.ok(lost, 3)
        pending = self.row()["item_change_id"]
        done, added = self.delta(lambda: self.tl("set", LIST, "r1", "--field", "item_status=waiting",
                                                 "--decision", "defer", "--reason", "C6 first",
                                                 "--as", "bob"))
        self.ok(done)
        self.assertIn(f"superseding unrecorded change {pending} by alice", done.stderr)
        self.assertEqual(len(added), 1, [e["data"].get("change_id") for e in added])
        self.assertEqual((added[0]["data"].get("decision") or {}).get("made_by"), "bob")
        self.assertNotEqual(added[0]["data"]["change_id"], pending)

    def test_different_close_reason_is_a_change(self):
        self.ok(self.tl("done", LIST, "r1", "--reason", "landed A", "--as", "alice"))
        first = self.row()["item_change_id"]
        done, added = self.delta(lambda: self.tl("done", LIST, "r1", "--reason", "landed B",
                                                 "--as", "alice"))
        self.ok(done)
        self.assertEqual(len(added), 1, done.stdout)
        self.assertEqual(added[0]["data"].get("close_reason"), "landed B")
        self.assertNotEqual(self.row()["item_change_id"], first)
        done, added = self.delta(lambda: self.tl("done", LIST, "r1", "--reason", "landed B",
                                                 "--as", "alice"))
        self.ok(done)
        self.assertEqual(added, [], "the same reason again is no change")
        self.assertIn("already recorded", done.stdout)

    def test_identical_rerun_is_only_the_resend(self):
        call = ("set", LIST, "r1", "--field", "item_status=waiting", "--decision", "defer",
                "--reason", "C6 first", "--as", "alice")
        undo = self.door_away()
        lost = self.tl(*call)
        undo()
        self.ok(lost, 3)
        change, changed_at = self.row()["item_change_id"], self.row()["item_changed_at"]
        done, added = self.delta(lambda: self.tl(*call))
        self.ok(done)
        self.assertEqual(len(added), 1, [e["data"].get("change_id") for e in added])
        self.assertEqual(added[0]["data"]["change_id"], change)
        self.assertEqual(added[0]["data"]["changed_at"], changed_at)
        self.assertEqual((added[0]["data"].get("decision") or {}).get("call"), "defer")


# ---------------------------------------------------------------------------
# AC4 — a finished row keeps its reason without losing its intent.
# ---------------------------------------------------------------------------

class FinishedRowKeepsItsReason(_Rest):

    def test_why_survives_the_close(self):
        self.ok(self.tl("set", LIST, "r1", "--field", "item_why=started for C4", "--as", "alice"))
        why = json.dumps(self.row()["item_why"]).encode("utf-8")
        self.ok(self.tl("done", LIST, "r1", "--reason", "landed 9879dc244", "--as", "alice"))
        self.assertEqual(json.dumps(self.row()["item_why"]).encode("utf-8"), why)
        self.assertEqual(self.row().get("item_close_reason"), "landed 9879dc244")

    def test_a_multi_line_close_reason_is_refused(self):
        """The one-line rule for a bare --reason on done (sa.skeptic 223, note 2: it was
        tested only through --decision)."""
        before = self.data().read_bytes()
        done = self.tl("done", LIST, "r1", "--reason", "landed\nand more", "--as", "alice")
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("--reason is ONE line", done.stdout + done.stderr)
        self.assertEqual(self.data().read_bytes(), before, "a refused close changed the list file")

    def test_close_reason_rides_the_row_and_the_event(self):
        for text in ("N2", "N3"):
            self.ok(self.tl("add", LIST, "--record", TASK, "--text", text, "--as", "alice"))
        done, added = self.delta(lambda: self.tl("done", LIST, "r1", "--reason", "landed",
                                                 "--as", "alice"))
        self.ok(done)
        self.assertEqual(self.row("r1").get("item_close_reason"), "landed")
        self.assertEqual([e["data"].get("close_reason") for e in added], ["landed"])
        done, added = self.delta(lambda: self.tl("drop", LIST, "r2", "--as", "alice"))
        self.ok(done)
        self.assertNotIn("item_close_reason", self.row("r2"), "a close with no --reason wrote one")
        self.assertEqual(len(added), 1)
        self.assertNotIn("close_reason", added[0]["data"])
        done, added = self.delta(lambda: self.tl("done", LIST, "r3", "--decision", "ship it",
                                                 "--reason", "verified", "--as", "alice"))
        self.ok(done)
        self.assertEqual(self.row("r3").get("item_close_reason"), "verified")
        self.assertEqual((added[0]["data"].get("decision") or {}).get("reason"), "verified")
        self.assertEqual(added[0]["data"].get("close_reason"), "verified")


# ---------------------------------------------------------------------------
# AC5 — the one position reader carries what boot and recovery read.
# ---------------------------------------------------------------------------

#: The keys the first slice's position entry carries for a row with a record.
SLICE_ENTRY_KEYS = {"item_id", "item_rank", "item_status", "item_text", "item_why", "item_depends_on",
                    "item_record", "item_basis", "basis_now", "basis_state", "basis_changes",
                    "provenance", "record", "record_closed"}


class OnePositionReader(_Rest):

    def test_boot_shows_the_call(self):
        """The full and the bounded boot block, in process, through the two functions the boot
        packet builds them with (dev-spec item 11): SurrogateStudio has no boot surface."""
        self.ok(self.tl("set", LIST, "r1", "--decision", "defer until C6", "--reason", "C4 builds on it",
                        "--as", "alice"))
        from lib import orient_boot_current
        full = orient_boot_current._working_position(self.root, "alice")
        bounded = orient_boot_current._lean_position(full, 400)
        for block in (full, bounded):
            row = next(r for r in block["rows"] if r["item_id"] == "r1")
            decision = (row.get("provenance") or {}).get("decision") or {}
            self.assertEqual(decision.get("call"), "defer until C6", block)
            self.assertEqual(decision.get("made_by"), "alice")

    def test_position_carries_note_evidence_and_handle(self):
        handle = "agents/sa/sa.skeptic/activation-log/215-argus-a201-record.md"
        self.ok(self.tl("set", LIST, "r1", "--field", "item_status=waiting", "--field", "item_note=n",
                        "--field", "item_evidence=9879dc244", "--field", f"item_handle={handle}",
                        "--as", "alice"))
        entry = self.position()
        self.assertEqual((entry.get("item_note"), entry.get("item_evidence"), entry.get("item_handle")),
                         ("n", "9879dc244", handle))
        self.ok(self.tl("add", LIST, "--record", TASK, "--text", "plain", "--as", "alice"))
        plain = self.position(item="r2")
        self.assertEqual(set(plain), SLICE_ENTRY_KEYS, "a plain row no longer projects as the slice's")
        self.assertNotIn("decision", plain["provenance"])

    def test_handle_is_caller_writable(self):
        done = self.ok(self.tl("set", LIST, "r1", "--field", "item_handle=vault/boot-runs/x/run.jsonl",
                               "--as", "alice"))
        self.assertNotIn("never typed", done.stderr)
        self.assertEqual(self.row().get("item_handle"), "vault/boot-runs/x/run.jsonl")


# ---------------------------------------------------------------------------
# AC6 — one join over a scope, one judgment predicate.
# ---------------------------------------------------------------------------

class OneJoinOnePredicate(_Rest):

    def plant_legacy_ruling(self, uid: str, key: str = "record_uid") -> dict:
        """A ruling naming its work under a LEGACY key, written by hand as a stream line:
        tropo-judgement.py always writes data.work, so a ruling it writes cannot tell the two
        joins apart (review 215, note 12). Shaped as a real event on this bus."""
        template = stream_lines(self.root)[-1]
        event = {**template, "type": "tropo.ruling.recorded",
                 "id": template["id"] + "-legacy", "event_uid": template["id"] + "-legacy",
                 "time": "2099-01-01T00:00:00Z",
                 "data": {key: uid, "words": "Ruled on the parent.", "said_by": "mike",
                          "recorded_by": "alice"}}
        for field in ("subject", "work"):
            event.pop(field, None)
        streams = self.root / "vault" / "events" / "streams"
        target = sorted(streams.glob("*.jsonl"))[0]
        with target.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")
        return event

    def test_legacy_keyed_parent_ruling_is_found(self):
        planted = self.plant_legacy_ruling(PROJECT)
        self.studio.judgement("decision", INBOX)          # outside walk_scope: never counted
        scope = list_rows.judgment_scope(self.root, TASK)
        self.assertIn(PROJECT, scope, "fixture premise: the parent is in the task's scope")
        latest = list_rows.read_judgments(self.root, scope)["latest"]
        self.assertIsNotNone(latest, "the legacy-keyed ruling on the parent was not found")
        self.assertEqual(latest.get("type"), "tropo.ruling.recorded")
        self.assertEqual(latest["data"].get("record_uid"), planted["data"]["record_uid"])
        loaded = list_rows.load_judgments(self.root)
        self.assertTrue(work_activity.about_any(loaded["events"], [PROJECT]))
        self.assertFalse(any(e["data"].get("work") == INBOX
                             for e in work_activity.about_any(loaded["events"], scope)),
                         "a decision on the inbox counted in the task's scope")

    def test_about_any_is_about_over_a_set(self):
        self.ok(self.tl("set", LIST, "r1", "--decision", "defer", "--reason", "why", "--as", "alice"))
        events = stream_lines(self.root)
        for uid in (TASK, PROJECT, INBOX):
            self.assertEqual(work_activity.about_any(events, [uid]), work_activity.about(events, uid))

    def test_row_decision_is_a_judgement(self):
        self.ok(self.tl("set", LIST, "r1", "--decision", "defer", "--reason", "C6 first", "--as", "alice"))
        self.ok(self.tl("set", LIST, "r1", "--field", "item_text=ordinary", "--as", "alice"))
        rows = work_activity.judgements(work_activity.about(stream_lines(self.root), TASK))
        folded = [row for row in rows if row["type"] == "tropo.list.row_changed"]
        self.assertEqual(len(folded), 1, rows)
        self.assertEqual(set(folded[0]), {"event", "type", "time", "call", "reason", "made_by"})
        self.assertEqual((folded[0]["call"], folded[0]["reason"], folded[0]["made_by"]),
                         ("defer", "C6 first", "alice"))


# =============================== AC7-AC9 (part B) ===============================

# AC7 calls list_rows.rows_pointing_at in process on the first slice's SurrogateStudio. AC8 runs
# both task-orient paths as subprocesses: on a clone of the first slice's two-clone fixture
# (BothOrientPaths) and on test_orient_adoption's BootFixture, whose on-disk audience policy a
# subprocess reads (PacketViewerScope, TextPathViewerScope). AC9 is the two-clone fixture itself.
# Every subprocess this region starts runs with GIT_* and TROPO_* scrubbed, its cwd pinned and
# stdin closed, carrying only the tool-call log's telemetry pair (a temp root, origin test): a
# real tool logs into the Studio its FILE lives in whatever --root it is given, and BootFixture
# runs this tree's own tools (tests/git_env.child_env_keeping_telemetry says why).

import copy  # noqa: E402
import sqlite3  # noqa: E402

try:
    from . import test_orient_adoption as _pointing_adoption
    from . import test_v1102_slice_two_clones_f015ead18727 as _pointing_two_clones
    from .git_env import child_env_keeping_telemetry as _pointing_env
except ImportError:
    import test_orient_adoption as _pointing_adoption  # noqa: E402
    import test_v1102_slice_two_clones_f015ead18727 as _pointing_two_clones  # noqa: E402
    from git_env import child_env_keeping_telemetry as _pointing_env  # noqa: E402

#: The tool-call log's telemetry pair, as every subprocess below carries it.
_POINTING_TELEMETRY = ("TROPO_TELEMETRY_ROOT", "TROPO_ORIGIN")

#: What the text path's rows block says it was read from (tropo-orient.py ROWS_POINTING_BASIS).
POINTING_BASIS = "working lists on this clone, as --as may see them"
#: The command both paths name when a list or a basis source lies outside their index.
POINTING_REBUILD = "python3 vault/tools/tropo-rebuild-index.py --apply"


def _pointing_run(tool: Path, *args: str, cwd: Path) -> subprocess.CompletedProcess:
    """One Studio tool as a subprocess: GIT_* and TROPO_* scrubbed but the telemetry pair,
    cwd pinned, stdin closed."""
    return subprocess.run([sys.executable, "-B", str(tool), *args], cwd=cwd,
                          env=_pointing_env(strip=("GIT_", "TROPO_")), stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=600)


def _pointing_event(root: Path, *, seq: int, source: str, source_uid: str, time: str,
                    data: dict, stream: str = "0bb1e55000000001") -> str:
    """One tropo.list.row_changed line written by hand into a writer stream, shaped as the emit
    door writes one and as a fetch delivers it (BootFixture registers no emit identity, so no
    gesture can emit there: dev-spec item 11). Returns the event's uid."""
    uid = f"evt_{stream}_{seq:08d}"
    event = {"specversion": "1.0", "type": "tropo.list.row_changed", "source": source,
             "time": time, "source_uid": source_uid, "lifecycle": "evergreen", "data": data,
             "id": uid, "event_uid": uid, "writer_instance_uid": stream, "stream_uid": stream,
             "local_seq": seq}
    path = Path(root) / "vault" / "events" / "streams" / f"{stream}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")
    return uid


# ---------------------------------------------------------------------------
# AC7 — a record shows the rows that point at it (list_rows.rows_pointing_at, in process).
# ---------------------------------------------------------------------------

class _PointingStudio(unittest.TestCase):
    """AC7's fixture: SurrogateStudio, working lists written as `tropo-list new` leaves them.
    Rows are written straight to their data files, because the READER is under test, except in
    test_rows_are_position_entries_in_order, whose entries carry real gestures' provenance."""

    ALICE_LIST = LIST            # 11570001, SurrogateStudio's own working list uid
    BOB_LIST = "11570002"
    CAROL_LIST = "11570003"      # the third agent's working list

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v1102-rest-a-pointing-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = SurrogateStudio(self.tmp)
        self.root = self.studio.root

    def working(self, uid: str, owner: str, rows=()) -> Path:
        data = self.studio.working_list(uid=uid, owner=owner)
        list_rows.write_rows(data, rows)
        return data

    def third_agent(self) -> None:
        """carol's working list: one open row on TASK, which every AC7 control leaves found."""
        self.working(self.CAROL_LIST, "carol",
                     [{"item_id": "r1", "item_record": TASK, "item_text": "carol's open row"}])

    def assert_third_agent_found(self, result: dict) -> None:
        self.assertEqual(result["outcome"], "found", result)
        carol = [(row.get("list"), row.get("item_id"), row.get("item_record"))
                 for row in result["rows"] if row.get("owner") == "carol"]
        self.assertEqual(carol, [(self.CAROL_LIST, "r1", TASK)],
                         "the third agent's open row on the record is not found")

    def gesture(self, *args: str) -> subprocess.CompletedProcess:
        """tropo-list.py, the surrogate's own copy, as a subprocess."""
        done = _pointing_run(self.root / "vault" / "tools" / "tropo-list.py", *args, cwd=self.root)
        self.assertEqual(done.returncode, 0, f"{args}\n{done.stdout}\n{done.stderr}")
        return done

    def assert_names_nothing(self, result: dict, *names: str) -> None:
        text = json.dumps(result, sort_keys=True)
        for name in names:
            self.assertNotIn(name, text, f"{name!r} is named in {result}")


class RowsPointingAtARecord(_PointingStudio):
    """AC7. Every outcome is asserted as the exact field, never by truthiness, and each case
    plants the row the filter must drop beside a row it must keep."""

    def test_a_third_agents_open_row_stays_found(self):
        """A third agent's open row is found, whoever owns the working list.

        AC7's evidence: it stays found under each of the first six controls, so this green
        case is their pair."""
        self.working(self.ALICE_LIST, "alice", [{"item_id": "r1", "item_record": TASK, "item_text": "a"}])
        self.working(self.BOB_LIST, "bob", [{"item_id": "r1", "item_record": DEP, "item_text": "b"}])
        self.third_agent()
        result = list_rows.rows_pointing_at(self.root, TASK)
        # The frozen shape C5 consumes (dev-spec item 8b).
        self.assertEqual(set(result), {"outcome", "rows", "omitted", "unreadable_lists", "withheld",
                                       "unindexed", "reason"})
        self.assert_third_agent_found(result)
        self.assertEqual(sorted((row["owner"], row["list"], row["item_id"]) for row in result["rows"]),
                         [("alice", self.ALICE_LIST, "r1"), ("carol", self.CAROL_LIST, "r1")])
        self.assertEqual((result["withheld"], result["unindexed"], result["unreadable_lists"],
                          result["omitted"]), (0, 0, [], 0))

    def test_finished_rows_are_excluded(self):
        self.third_agent()
        self.working(self.ALICE_LIST, "alice", [
            {"item_id": "r1", "item_record": TASK, "item_text": "open, no status"},
            {"item_id": "r2", "item_record": TASK, "item_text": "waiting", "item_status": "waiting"},
            {"item_id": "r3", "item_record": TASK, "item_text": "finished", "item_status": "done"},
            {"item_id": "r4", "item_record": TASK, "item_text": "dropped", "item_status": "dropped"},
            {"item_id": "r5", "item_record": DEP, "item_text": "finished elsewhere", "item_status": "done"},
        ])
        # Premise: the finished rows name the record on file, so only the filter can drop them.
        on_file = {row["item_id"]: row for row in self.studio.rows(self.ALICE_LIST)}
        self.assertEqual([on_file[i]["item_record"] for i in ("r3", "r4")], [TASK, TASK])
        result = list_rows.rows_pointing_at(self.root, TASK)
        self.assert_third_agent_found(result)
        self.assertEqual([row["item_id"] for row in result["rows"] if row["owner"] == "alice"],
                         ["r1", "r2"], "a finished row (done or dropped) is not a pointing row")
        # A record whose only rows are finished reads none, never found.
        finished_only = list_rows.rows_pointing_at(self.root, DEP)
        self.assertEqual((finished_only["outcome"], finished_only["rows"]), ("none", []))

    def test_only_working_lists_count(self):
        self.third_agent()
        queue, bobs = "11570a01", "11570a02"
        # The build queue's shape (f015a8c0fecb): minted from list.template.md, so it keeps the
        # commented `# list_kind: working` line, and it declares no kind of its own.
        data = template_list(self.root, queue, "metis")
        list_rows.write_rows(data, [{"item_id": "r1", "item_record": TASK, "item_text": "queued build"}])
        data = template_list(self.root, bobs, "bob", working=True)
        list_rows.write_rows(data, [{"item_id": "r1", "item_record": TASK, "item_text": "bob's row"}])
        wrapper = (self.root / "vault" / "files" / f"{queue}.md").read_text(encoding="utf-8")
        self.assertIn("# list_kind: working", wrapper)
        self.assertNotIn("\nlist_kind:", wrapper, "fixture premise: the queue declares no kind")
        self.assertEqual(list_rows.read_rows(self.root / "vault" / "lists" / f"{queue}.jsonl")[0]["item_record"],
                         TASK, "fixture premise: the queue's open row names the record")
        # The Studio's own kind check (the one working_list reads) agrees: the queue is no one's.
        self.assertEqual(list_rows.working_list_candidates(self.root, "metis"), [])
        self.assertEqual(list_rows.working_list_candidates(self.root, "bob"), [bobs])
        result = list_rows.rows_pointing_at(self.root, TASK)
        self.assert_third_agent_found(result)
        self.assertEqual(sorted((row["owner"], row["list"]) for row in result["rows"]),
                         [("bob", bobs), ("carol", self.CAROL_LIST)],
                         "a template-minted working list counts; the queue beside it never does")
        self.assert_names_nothing(result, queue, "metis", "queued build")

    def test_none_and_unavailable_are_distinct(self):
        # Five working lists: bob's row file is unreadable, and the other four point elsewhere
        # than PROJECT (carol's, the third agent's, at TASK).
        self.third_agent()
        self.working(self.ALICE_LIST, "alice", [{"item_id": "r1", "item_record": TASK, "item_text": "a"}])
        torn = self.working(self.BOB_LIST, "bob")
        torn.write_text("{torn\n", encoding="utf-8")
        self.working("11570004", "dave", [{"item_id": "r1", "item_record": DEP, "item_text": "d"}])
        self.working("11570005", "erin", [{"item_id": "r1", "item_record": PLAN, "item_text": "e"},
                                          {"item_id": "r2", "item_text": "no record"}])
        for owner in ("alice", "bob", "carol", "dave", "erin"):
            self.assertEqual(len(list_rows.working_list_candidates(self.root, owner)), 1, owner)

        unavailable = list_rows.rows_pointing_at(self.root, PROJECT)
        self.assertEqual(unavailable["outcome"], "unavailable", unavailable)
        self.assertEqual(unavailable["rows"], [])
        self.assertEqual([(item["list"], item["owner"]) for item in unavailable["unreadable_lists"]],
                         [(self.BOB_LIST, "bob")])
        self.assertIn(self.BOB_LIST, unavailable["reason"])
        # Found beats unavailable, and the unreadable list is still named: in every outcome.
        found = list_rows.rows_pointing_at(self.root, TASK)
        self.assert_third_agent_found(found)
        self.assertEqual([item["list"] for item in found["unreadable_lists"]], [self.BOB_LIST])

        list_rows.write_rows(torn, [{"item_id": "r1", "item_record": DEP, "item_text": "repaired"}])
        none = list_rows.rows_pointing_at(self.root, PROJECT)
        self.assertEqual((none["outcome"], none["rows"], none["unreadable_lists"], none["reason"]),
                         ("none", [], [], None), none)

        # A wrapper whose read raises OSError: a directory where the wrapper file should be
        # (IsADirectoryError for any user, where a chmod-000 file is still readable by root).
        broken = self.root / "vault" / "files" / "11570006.md"
        broken.mkdir()
        with self.assertRaises(OSError):
            broken.read_text(encoding="utf-8")
        named = list_rows.rows_pointing_at(self.root, PROJECT)
        self.assertEqual(named["outcome"], "unavailable", named)
        self.assertEqual([(item["list"], item["owner"]) for item in named["unreadable_lists"]],
                         [("vault/files/11570006.md", None)])
        self.assertIn("vault/files/11570006.md", named["reason"])

    def test_list_fetched_without_rebuild_is_read(self):
        self.third_agent()
        self.working(self.ALICE_LIST, "alice", [{"item_id": "r1", "item_record": TASK, "item_text": "a"}])
        self.studio.build_index()
        indexed = list_rows._index_list_wrappers(self.root)
        self.assertIsNotNone(indexed, "fixture premise: the index was built")
        self.assertEqual(sorted(path.name for path in indexed),
                         [f"{self.ALICE_LIST}.md", f"{self.CAROL_LIST}.md"],
                         "fixture premise: the index finds the lists written before it")
        # bob's working list arrives by a fetch: wrapper and row file, and no rebuild.
        self.working(self.BOB_LIST, "bob", [{"item_id": "r1", "item_record": TASK, "item_text": "fetched"}])
        self.assertNotIn(f"{self.BOB_LIST}.md", [path.name for path in list_rows._index_list_wrappers(self.root)],
                         "fixture premise: the index lags the fetch")
        result = list_rows.rows_pointing_at(self.root, TASK)
        self.assert_third_agent_found(result)
        self.assertEqual([(row["list"], row["item_id"], row["item_text"])
                          for row in result["rows"] if row["owner"] == "bob"],
                         [(self.BOB_LIST, "r1", "fetched")],
                         "a working list fetched without a rebuild is not read")

    def test_rows_are_position_entries_in_order(self):
        self.third_agent()
        # alice: three rows by gesture, one elsewhere; r2 ranked above r1; r1 waiting on DEP.
        self.studio.working_list(uid=self.ALICE_LIST, owner="alice")
        self.gesture("add", self.ALICE_LIST, "--as", "alice", "--record", TASK, "--text", "alice later",
                     "--field", f"item_depends_on={DEP}")
        self.gesture("add", self.ALICE_LIST, "--as", "alice", "--record", TASK, "--text", "alice first")
        self.gesture("add", self.ALICE_LIST, "--as", "alice", "--record", DEP, "--text", "alice elsewhere")
        self.gesture("rank", self.ALICE_LIST, "r2", "--as", "alice", "--to", "1")
        self.gesture("set", self.ALICE_LIST, "r1", "--as", "alice", "--field", "item_status=waiting")
        # bob's list uid sorts BEFORE alice's, so an order by list uid alone reads bob first.
        bob_list = "11570000"
        self.studio.working_list(uid=bob_list, owner="bob")
        self.gesture("add", bob_list, "--as", "bob", "--record", TASK, "--text", "bob's")
        # The file order is not the rank order (a merge or a hand edit can leave any order).
        data = self.root / "vault" / "lists" / f"{self.ALICE_LIST}.jsonl"
        list_rows.write_rows(data, sorted(list_rows.read_rows(data), key=lambda row: row["item_id"]))
        self.assertEqual([row["item_id"] for row in list_rows.read_rows(data)], ["r1", "r2", "r3"])

        result = list_rows.rows_pointing_at(self.root, TASK)
        self.assert_third_agent_found(result)
        self.assertEqual([(row["owner"], row["list"], row["item_id"]) for row in result["rows"]],
                         [("alice", self.ALICE_LIST, "r2"), ("alice", self.ALICE_LIST, "r1"),
                          ("bob", bob_list, "r1"), ("carol", self.CAROL_LIST, "r1")],
                         "rows are ordered by owner, then list uid, then rank within a list")
        positions = {owner: list_rows.open_position(self.root, owner) for owner in ("alice", "bob", "carol")}
        alice = {entry["item_id"]: entry for entry in positions["alice"]["rows"]}
        # Premise: the entries carry the fields a narrower row would drop.
        self.assertEqual((alice["r1"]["item_status"], alice["r1"]["item_rank"], alice["r1"]["item_depends_on"]),
                         ("waiting", 2, DEP))
        self.assertTrue(alice["r1"]["basis_changes"], alice["r1"])
        self.assertEqual(alice["r1"]["provenance"]["state"], "recorded")
        for row in result["rows"]:
            with self.subTest(owner=row["owner"], item=row["item_id"]):
                position = positions[row["owner"]]
                entry = {e["item_id"]: e for e in position["rows"]}.get(row["item_id"])
                self.assertIsNotNone(entry, f"open_position has no entry for {row}")
                self.assertEqual(row, {**entry, "owner": row["owner"], "list": position["uid"]})
        # Within a list, the order is open_position's.
        self.assertEqual([row["item_id"] for row in result["rows"] if row["owner"] == "alice"],
                         [e["item_id"] for e in positions["alice"]["rows"] if e["item_record"] == TASK])

    # The three viewer branches, each on a stub `visible` (dev-spec item 11): neither orient path
    # reaches the unresolved viewer, and the packet path never reaches the hidden record.

    def _two_lists_and_a_torn_one(self) -> None:
        self.working(self.ALICE_LIST, "alice", [{"item_id": "r1", "item_record": TASK, "item_text": "alice's row"}])
        self.third_agent()
        torn = self.working(self.BOB_LIST, "bob")
        torn.write_text("{torn\n", encoding="utf-8")
        # Premise: with no viewer, rows point at TASK and the torn list is named.
        public = list_rows.rows_pointing_at(self.root, TASK)
        self.assertEqual((public["outcome"], len(public["rows"])), ("found", 2), public)
        self.assertEqual([item["list"] for item in public["unreadable_lists"]], [self.BOB_LIST])

    def assert_empty_unavailable(self, result: dict) -> None:
        self.assertEqual(result["outcome"], "unavailable", result)
        self.assertEqual((result["rows"], result["withheld"], result["unindexed"],
                          result["unreadable_lists"], result["omitted"]), ([], 0, 0, [], 0), result)
        self.assertTrue(result["reason"])
        self.assert_names_nothing(result, self.ALICE_LIST, self.BOB_LIST, self.CAROL_LIST,
                                  "alice", "bob", "carol")

    def test_unresolved_viewer_shows_nothing(self):
        self._two_lists_and_a_torn_one()
        asked = []

        def unresolved(uids):
            asked.append(set(uids))
            return None

        result = list_rows.rows_pointing_at(self.root, TASK, visible=unresolved)
        self.assertTrue(asked, "the stub viewer was never asked")
        self.assert_empty_unavailable(result)

    def test_hidden_record_shows_nothing(self):
        self._two_lists_and_a_torn_one()
        asked = []

        def hides_the_record(uids):
            asked.append(set(uids))
            return set(uids) - {TASK}

        lists = {self.ALICE_LIST, self.BOB_LIST, self.CAROL_LIST}
        self.assertEqual(hides_the_record(lists), lists, "fixture premise: the stub keeps every list")
        asked.clear()
        result = list_rows.rows_pointing_at(self.root, TASK, visible=hides_the_record)
        self.assertTrue(any(TASK in uids for uids in asked), "the record was never asked about")
        self.assert_empty_unavailable(result)

    def test_hidden_unreadable_list_is_not_disclosed(self):
        denied, owner = "11570d01", "orla"
        data = self.working(self.ALICE_LIST, "alice",
                            [{"item_id": "r1", "item_record": TASK, "item_text": "the only pointing row"}])
        self.working(denied, owner).write_text("{torn\n", encoding="utf-8")

        def denies(uids):
            return set(uids) - {denied}

        # Premise: with no viewer the torn list IS named, so only the viewer can hide it.
        self.assertEqual([item["list"] for item in list_rows.rows_pointing_at(self.root, TASK)["unreadable_lists"]],
                         [denied])
        result = list_rows.rows_pointing_at(self.root, TASK, visible=denies)
        self.assertEqual(result["outcome"], "found", result)
        self.assertEqual([(row["owner"], row["list"], row["item_id"]) for row in result["rows"]],
                         [("alice", self.ALICE_LIST, "r1")])
        self.assertEqual((result["unreadable_lists"], result["withheld"], result["unindexed"]), ([], 0, 0))
        self.assert_names_nothing(result, denied, owner)

        # With that visible row finished: none, never unavailable.
        list_rows.write_rows(data, [{"item_id": "r1", "item_record": TASK, "item_text": "the only pointing row",
                                     "item_status": "done"}])
        self.assertEqual(list_rows.rows_pointing_at(self.root, TASK)["outcome"], "unavailable",
                         "fixture premise: with no viewer the torn list makes it unavailable")
        quiet = list_rows.rows_pointing_at(self.root, TASK, visible=denies)
        self.assertEqual((quiet["outcome"], quiet["rows"], quiet["unreadable_lists"], quiet["reason"]),
                         ("none", [], [], None), quiet)
        self.assert_names_nothing(quiet, denied, owner)

        # A wrapper whose read fails cannot be shown visible, so it is hidden as well.
        broken = self.root / "vault" / "files" / "11570d02.md"
        broken.mkdir()
        self.assertIn("vault/files/11570d02.md",
                      [item["list"] for item in list_rows.rows_pointing_at(self.root, TASK)["unreadable_lists"]])
        quiet = list_rows.rows_pointing_at(self.root, TASK, visible=denies)
        self.assertEqual((quiet["outcome"], quiet["unreadable_lists"], quiet["reason"]), ("none", [], None), quiet)
        self.assert_names_nothing(quiet, "11570d02")

    def test_only_a_source_a_file_carries_is_withheld_for_the_index(self):
        """argus-a202's ruling 1749 (sa.skeptic 223, finding 1), both halves. A basis source
        outside `indexed` withholds the row's basis and names the rebuild ONLY when a file
        carries it; a uid no file carries is the chain's own `missing`, which no rebuild can
        supply, so the row keeps its basis and no rebuild is named. The viewer sees everything
        here, so the index rule is the only one acting."""
        nowhere = "deadbeef"
        self.assertFalse(any(nowhere in path.name for path in (self.root / "vault" / "files").glob("*.md")),
                         "fixture premise: no file carries the missing uid")
        self.assertTrue(any(DEP in path.name for path in (self.root / "vault" / "files").glob("*.md")),
                        "fixture premise: a file carries DEP")
        sees_all = lambda uids: set(uids)  # noqa: E731
        data = self.working(self.ALICE_LIST, "alice", [
            {"item_id": "r1", "item_record": TASK, "item_text": "waits on a uid no file carries",
             "item_depends_on": nowhere}])
        # What an index built now would hold: every file's uid, the list's wrapper included.
        indexed = {path.stem.rsplit("-", 1)[-1] for path in (self.root / "vault" / "files").glob("*.md")}
        self.assertIn(self.ALICE_LIST, indexed, "fixture premise: the list itself is indexed")

        # Half one: the only outside source has no file.
        result = list_rows.rows_pointing_at(self.root, TASK, visible=sees_all, indexed=indexed)
        row = next(row for row in result["rows"] if row["item_id"] == "r1")
        self.assertNotEqual(row["basis_state"], "withheld", row)
        self.assertIn(nowhere, row.get("basis_now", ""), "the basis no longer states the missing source")
        self.assertIsNone(result["reason"], "a rebuild was named for a uid no file carries")

        # Half two: a source with a file, outside `indexed`, still withholds and names the rebuild.
        list_rows.write_rows(data, [
            {"item_id": "r1", "item_record": TASK, "item_text": "waits on a uid no file carries",
             "item_depends_on": nowhere},
            {"item_id": "r2", "item_record": TASK, "item_text": "waits on a record the index lacks",
             "item_depends_on": DEP}])
        result = list_rows.rows_pointing_at(self.root, TASK, visible=sees_all, indexed=indexed - {DEP})
        rows = {row["item_id"]: row for row in result["rows"]}
        self.assertEqual(rows["r2"]["basis_state"], "withheld", rows["r2"])
        self.assertNotIn("basis_now", rows["r2"])
        self.assertIn(POINTING_REBUILD, result["reason"] or "")
        self.assertNotEqual(rows["r1"]["basis_state"], "withheld", rows["r1"])


# ---------------------------------------------------------------------------
# AC8 — both task-orient paths carry the block (two-clone fixture, tropo-orient.py copied in).
# ---------------------------------------------------------------------------

class _PointingClones(_pointing_two_clones._TwoClones):
    """The first slice's two-clone fixture with tropo-orient.py added to the tools each clone
    runs (the slice's SLICE_TOOLS lacks it; its module is not edited). The text path reads the
    Studio beside its own file and refuses --root, so each clone runs its own copy."""

    def setUp(self):
        super().setUp()
        for clone in (self.one, self.two):
            shutil.copy2(TOOLS / "tropo-orient.py", clone.root / "vault" / "tools" / "tropo-orient.py")

    def run_in(self, clone, name: str, *args: str) -> subprocess.CompletedProcess:
        done = _pointing_run(clone.root / "vault" / "tools" / name, *args, cwd=clone.root)
        self.assertEqual(done.returncode, 0, f"{name} {args}\n{done.stdout}\n{done.stderr}")
        return done

    def packet(self, clone, task: str, as_agent: str) -> dict:
        done = self.run_in(clone, "tropo-orient.py", "--root", str(clone.root), "--task", task,
                           "--as", as_agent, "--packet")
        packet = json.loads(done.stdout)
        self.assertIsInstance(packet.get("evidence"), dict, done.stdout[:2000])
        return packet["evidence"]

    def rows_block(self, evidence: dict, anchor: str) -> dict:
        """The resolved anchor first: a null block for an unresolved anchor must never pass as
        an empty one (lock review 220, note 14)."""
        self.assertEqual(evidence.get("anchor"), {"uid": anchor, "status": "resolved"})
        self.assertIn("rows_pointing_at", evidence, "the packet carries no rows_pointing_at block")
        block = evidence["rows_pointing_at"]
        self.assertIsInstance(block, dict, block)
        return block

    @staticmethod
    def rows_of(clone, uid: str) -> list:
        return list_rows.read_rows(clone.root / "vault" / "lists" / f"{uid}.jsonl")


class BothOrientPaths(_PointingClones):
    """AC8, both paths. Each method asserts one path, so a control on the packet path cannot
    be hidden by the text path, or the other way round."""

    NOWHERE = "7a5c0fff"   # governed-uid-shaped, and no record has it

    def test_packet_carries_the_rows(self):
        expected = list_rows.rows_pointing_at(self.one.root, TASK)
        self.assertEqual([(row["owner"], row["list"], row["item_id"]) for row in expected["rows"]],
                         [("alice", LIST, "r1")], "fixture premise: the seed row points at TASK")
        block = self.rows_block(self.packet(self.one, TASK, "alice"), TASK)
        # Every list and basis source here is visible and indexed: the block is the reader's.
        self.assertEqual(block, expected)
        self.assertEqual((block["outcome"], block["withheld"], block["unindexed"]), ("found", 0, 0))
        # A --task that names no record: unresolved, and null, as a denied task would read.
        evidence = self.packet(self.one, self.NOWHERE, "alice")
        self.assertEqual(evidence.get("anchor"), {"uid": None, "status": "unresolved-or-not-visible"})
        self.assertIn("rows_pointing_at", evidence)
        self.assertIsNone(evidence["rows_pointing_at"], "an unresolved anchor's block is null")

    def test_text_path_carries_the_rows(self):
        expected = list_rows.rows_pointing_at(self.one.root, TASK)
        self.assertEqual(expected["outcome"], "found", "fixture premise: the seed row points at TASK")
        done = self.run_in(self.one, "tropo-orient.py", "--task", TASK, "--as", "alice", "--json")
        answer = json.loads(done.stdout)
        self.assertTrue(answer.get("ok"), answer)
        self.assertIn("rows_pointing_at", answer, "the text path's --json answer carries no block")
        self.assertEqual(answer["rows_pointing_at"], {**expected, "basis": POINTING_BASIS})
        # The text rendering states its basis and names the row.
        text = self.run_in(self.one, "tropo-orient.py", "--task", TASK, "--as", "alice").stdout
        self.assertIn("WORKING-LIST ROWS POINTING HERE", text)
        self.assertIn(POINTING_BASIS, text)
        self.assertIn(f"alice · list {LIST} · row r1: N1", text)


# ---------------------------------------------------------------------------
# AC8 — withholding on a real on-disk audience policy (test_orient_adoption.BootFixture).
# ---------------------------------------------------------------------------

class _PointingPolicy(_pointing_adoption.BootFixture):
    """BootFixture's viewer, sage (party 7b921d17), is its policy's only member, so nothing is
    denied until the policy is re-installed with another principal as the group's only member
    (test_orient_adoption.py:624-625), and a wrapper written after the last rebuild is withheld
    only because the projection does not hold it. So the anchor and the list meant to be seen
    are `extraction_scope: ship` (the os segment every viewer sees); the denied list and the
    denied dependency keep the template's argo-reference (private). The index is rebuilt after
    planting, and each test asserts the denied uids indexed and their rows shown BEFORE it
    re-installs the policy, so what denies them is the policy, never the index."""

    ANCHOR = "abcd0a01"
    SEEN = "abcd0a11"          # sage's working list, os segment
    DENIED = "abcd0a21"        # orla's working list, private
    DENIED_DEP = "abcd0a31"    # a private record a seen row depends on
    OWNER = "orla"
    WORDS = ("quillwort", "marramgrass")     # the denied row's own words: item_text, item_why
    SENTINEL = "sentinelbrackish"            # the denied dependency's status
    OTHER = "12345678"

    def setUp(self):
        # BootFixture copies os.environ into self.env for its own calls, which run this tree's
        # tools: carry the telemetry pair there too, so they never log into this tree.
        telemetry = {key: value for key, value in _pointing_env(strip=()).items() if key in _POINTING_TELEMETRY}
        with mock.patch.dict(os.environ, telemetry):
            super().setUp()
        files = self.root / "vault" / "files"
        (files / f"{self.ANCHOR}.md").write_text(
            f"---\nuid: {self.ANCHOR}\ntitle: Planted anchor\ntype: task\nstatus: active\nstate: active\n"
            f"owner: sage\nextraction_scope: ship\n---\nThe record the planted rows point at.\n",
            encoding="utf-8")
        (files / f"{self.DENIED_DEP}.md").write_text(
            f"---\nuid: {self.DENIED_DEP}\ntitle: Private prerequisite\ntype: task\nstatus: {self.SENTINEL}\n"
            f"state: active\nowner: sage\nextraction_scope: argo-reference\n---\nPrivate.\n",
            encoding="utf-8")
        seen = template_list(self.root, self.SEEN, "sage", working=True, scope="ship")
        denied = template_list(self.root, self.DENIED, self.OWNER, working=True)
        plain = {"item_id": "r1", "item_rank": 1, "item_record": self.ANCHOR,
                 "item_text": "seen row, every basis source visible"}
        waiting = {"item_id": "r2", "item_rank": 2, "item_record": self.ANCHOR,
                   "item_text": "seen row waiting on a private record", "item_depends_on": self.DENIED_DEP}
        waiting["item_basis"] = list_rows.basis_token(self.root, waiting, source="agent")
        waiting["item_changed_at"] = "2026-09-28T00:00:01.000000Z"
        waiting["item_change_id"] = "5ee0c4a90002"
        list_rows.write_rows(seen, [plain, waiting])
        # The waiting row's change, recorded on the bus, so its provenance carries a basis.
        self.waiting_event = _pointing_event(self.root, seq=1, source="/agents/sage", source_uid="7b921d17",
                                             time="2026-09-28T00:00:01Z", data={
            "list": self.SEEN, "row": "r2", "change_id": waiting["item_change_id"],
            "changed_at": waiting["item_changed_at"], "next": waiting["item_text"], "why": None,
            "depends_on": self.DENIED_DEP, "status": None, "rank": 2, "basis": waiting["item_basis"],
            "actor_source": "as", "work": self.ANCHOR,
            "headline": "add r2: item_depends_on, item_record, item_text"})
        list_rows.write_rows(denied, [{"item_id": "r1", "item_rank": 1, "item_record": self.ANCHOR,
                                       "item_text": self.WORDS[0], "item_why": self.WORDS[1]}])
        self.rebuild()

    def rebuild(self) -> None:
        done = _pointing_run(self.tools / "tropo-rebuild-index.py", "--vault-path", str(self.root),
                             "--apply", "--skip-rehydrate", cwd=self.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def indexed(self, uid: str) -> bool:
        conn = sqlite3.connect(f"file:{self.root / 'vault' / '00-index.sqlite'}?mode=ro", uri=True)
        try:
            return conn.execute("SELECT 1 FROM entries WHERE uid = ?", (uid,)).fetchone() is not None
        finally:
            conn.close()

    def reinstall(self) -> None:
        """Another principal the group's only member: sage then sees the os segment alone."""
        auth = self.auth
        auth._install_on_disk(self.root, [auth._group(auth.MIKE_GROUP_UID, "personal", members=[self.OTHER],
                                                      owner=self.OTHER)],
                              [auth._claim(self.OTHER), auth._claim(auth.MIKE_PRINCIPAL_UID)])

    def packet(self) -> tuple:
        """(the packet, its stdout) for --task ANCHOR --packet as sage, run as a subprocess."""
        done = _pointing_run(self.tools / "tropo-orient.py", "--root", str(self.root), "--task", self.ANCHOR,
                             "--as", "sage", "--packet", cwd=self.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        packet = json.loads(done.stdout)
        self.assertIsInstance(packet.get("evidence"), dict, done.stdout[:2000])
        return packet, done.stdout

    def rows_block(self, packet: dict) -> dict:
        evidence = packet["evidence"]
        self.assertEqual(evidence.get("anchor"), {"uid": self.ANCHOR, "status": "resolved"})
        self.assertIn("rows_pointing_at", evidence, "the packet carries no rows_pointing_at block")
        block = evidence["rows_pointing_at"]
        self.assertIsInstance(block, dict, block)
        return block

    @staticmethod
    def keyed(block: dict) -> dict:
        return {(row.get("owner"), row.get("list"), row.get("item_id")): row for row in block["rows"]}

    def assert_denied_row_shown(self, block: dict) -> None:
        """Premise: before the re-install the denied list's row is shown, words and all."""
        row = self.keyed(block).get((self.OWNER, self.DENIED, "r1"))
        self.assertIsNotNone(row, f"fixture premise: the denied list's row is not shown before the re-install: {block}")
        self.assertEqual((row["item_text"], row["item_why"]), self.WORDS)
        self.assertEqual(block["withheld"], 0)

    def assert_nowhere(self, text: str, *names: str) -> None:
        for name in names:
            self.assertNotIn(name, text, f"{name!r} appears in the answer")


class PacketViewerScope(_PointingPolicy):
    """AC8 on the --packet path: the denial is the on-disk policy's, read by a subprocess."""

    def test_denied_list_is_withheld_and_counted(self):
        self.assertTrue(self.indexed(self.DENIED), "fixture premise: the denied list is indexed")
        before, _ = self.packet()
        self.assert_denied_row_shown(self.rows_block(before))
        self.reinstall()
        after, text = self.packet()
        block = self.rows_block(after)
        self.assertEqual((block["outcome"], block["withheld"], block["unindexed"]), ("found", 1, 0), block)
        self.assertEqual(sorted(self.keyed(block)), [("sage", self.SEEN, "r1"), ("sage", self.SEEN, "r2")])
        self.assert_nowhere(text, self.DENIED, self.OWNER, *self.WORDS)

    def test_hidden_basis_source_withholds_the_basis(self):
        self.assertTrue(self.indexed(self.DENIED_DEP), "fixture premise: the denied dependency is indexed")
        before, _ = self.packet()
        shown = self.keyed(self.rows_block(before)).get(("sage", self.SEEN, "r2"))
        self.assertIsNotNone(shown, "fixture premise: the seen row waiting on the dependency is shown")
        # Premise: before the re-install the row's basis names the dependency and its status.
        self.assertNotEqual(shown["basis_state"], "withheld", shown)
        self.assertIn(f"dep.{self.DENIED_DEP}={self.SENTINEL}/active", shown["item_basis"])
        self.assertIn(self.DENIED_DEP, shown["basis_now"])
        self.assertEqual(shown["item_depends_on"], self.DENIED_DEP)
        self.assertEqual((shown["provenance"]["state"], shown["provenance"]["event"]),
                         ("recorded", self.waiting_event))
        self.assertIn(self.DENIED_DEP, shown["provenance"]["basis"])
        self.reinstall()
        after, text = self.packet()
        block = self.rows_block(after)
        rows = self.keyed(block)
        withheld = rows.get(("sage", self.SEEN, "r2"))
        self.assertIsNotNone(withheld, "the row itself stays shown; only its basis is withheld")
        self.assertEqual(withheld["basis_state"], "withheld", withheld)
        for field in ("item_basis", "basis_now", "basis_changes"):
            self.assertNotIn(field, withheld)
        self.assertEqual(withheld["provenance"].get("state"), "recorded")
        self.assertNotIn("basis", withheld["provenance"])
        self.assertNotIn("item_depends_on", withheld, "the row names a uid its viewer may not see")
        # The rule is the row's, not the block's: a row whose sources are all visible keeps its basis.
        plain = rows.get(("sage", self.SEEN, "r1"))
        self.assertIsNotNone(plain, block)
        self.assertNotEqual(plain["basis_state"], "withheld", plain)
        self.assertIn("basis_now", plain)
        self.assert_nowhere(text, self.DENIED_DEP, self.SENTINEL)

    def test_list_missing_from_the_index_is_counted_apart(self):
        late, owner, words = "abcd0a41", "tamsin", "saltmarshrow"
        data = template_list(self.root, late, owner, working=True, scope="ship")
        list_rows.write_rows(data, [{"item_id": "r1", "item_rank": 1, "item_record": self.ANCHOR,
                                     "item_text": words}])
        self.assertFalse(self.indexed(late), "fixture premise: the late list is not indexed")
        packet, text = self.packet()
        block = self.rows_block(packet)
        self.assertEqual((block["unindexed"], block["withheld"]), (1, 0), block)
        self.assertIn(POINTING_REBUILD, block["reason"] or "")
        self.assert_nowhere(text, late, owner, words)
        self.rebuild()
        self.assertTrue(self.indexed(late))
        packet, _ = self.packet()
        block = self.rows_block(packet)
        self.assertEqual((block["unindexed"], block["withheld"]), (0, 0), block)
        row = self.keyed(block).get((owner, late, "r1"))
        self.assertIsNotNone(row, f"the late list's row is not shown after the rebuild: {block}")
        self.assertEqual(row["item_text"], words)

    def test_row_event_names_no_hidden_list(self):
        call, reason = "hold until the audit lands", "the audit changes the scope"
        denied_row = list_rows.read_rows(self.root / "vault" / "lists" / f"{self.DENIED}.jsonl")[0]
        event_uid = _pointing_event(self.root, seq=2, source=f"/agents/{self.OWNER}", source_uid="0e1a0e1a",
                                    time="2026-09-28T00:00:02Z", data={
            "list": self.DENIED, "row": "r1", "change_id": "0e1a0c4a0001",
            "changed_at": "2026-09-28T00:00:02.000000Z", "next": self.WORDS[0], "why": self.WORDS[1],
            "depends_on": None, "status": "waiting", "rank": 1,
            "basis": list_rows.basis_token(self.root, denied_row), "actor_source": "as", "work": self.ANCHOR,
            "decision": {"call": call, "reason": reason, "made_by": self.OWNER},
            "headline": f"set r1: item_status; decision: {call}"})
        self.assertTrue(self.indexed(self.DENIED), "fixture premise: the denied list is indexed")
        before, _ = self.packet()
        self.assert_denied_row_shown(self.rows_block(before))
        self.reinstall()
        after, text = self.packet()
        self.assertEqual(self.rows_block(after)["withheld"], 1)
        activity = after["evidence"].get("activity") or {}
        self.assertIn(event_uid, [row.get("event_id") for row in activity.get("events") or []],
                      "fixture premise: the row event reached the activity block")
        judgements = [entry for entry in (activity.get("about_work") or {}).get("judgements") or []
                      if entry.get("event") == event_uid]
        self.assertEqual([(entry.get("call"), entry.get("reason"), entry.get("made_by")) for entry in judgements],
                         [(call, reason, self.OWNER)], "the folded decision is not in the activity block")
        self.assert_nowhere(text, self.DENIED, *self.WORDS)
        # The owner shows only where event visibility shows it: the decision's maker, the sender.
        scrubbed = copy.deepcopy(after)
        for entry in scrubbed["evidence"]["activity"]["about_work"]["judgements"]:
            if entry.get("event") == event_uid:
                entry.pop("made_by", None)
        for row in scrubbed["evidence"]["activity"]["events"]:
            if row.get("event_id") == event_uid:
                row.pop("sender", None)
        self.assert_nowhere(json.dumps(scrubbed), self.OWNER)


class TextPathViewerScope(_PointingPolicy):
    """AC8 on the text path. It reads the Studio beside its own file and refuses --root, so the
    test runs a copy of vault/tools (tests excluded) inside the fixture's root, with --json. It
    passes the party uid: the text path resolves --as through vault/agents/*.md only, which
    BootFixture does not write, so `--as sage` would be the bare name, no member of the policy."""

    def text_path(self) -> tuple:
        done = _pointing_run(self.root / "vault" / "tools" / "tropo-orient.py", "--task", self.ANCHOR,
                             "--as", "7b921d17", "--json", cwd=self.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        answer = json.loads(done.stdout)
        self.assertTrue(answer.get("ok"), answer)
        self.assertIn("rows_pointing_at", answer, "the text path's --json answer carries no block")
        block = answer["rows_pointing_at"]
        self.assertIsInstance(block, dict, block)
        self.assertEqual(block.get("basis"), POINTING_BASIS)
        return block, done.stdout

    def test_text_path_withholds_denied_rows(self):
        shutil.copytree(self.tools, self.root / "vault" / "tools", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("tests", "__pycache__", "node_modules"))
        self.assertTrue(self.indexed(self.DENIED), "fixture premise: the denied list is indexed")
        before, _ = self.text_path()
        self.assert_denied_row_shown(before)
        self.reinstall()
        after, text = self.text_path()
        self.assertEqual((after["outcome"], after["withheld"], after["unindexed"]), ("found", 1, 0), after)
        self.assertEqual(sorted(self.keyed(after)), [("sage", self.SEEN, "r1"), ("sage", self.SEEN, "r2")])
        self.assert_nowhere(text, self.DENIED, self.OWNER, *self.WORDS)

    # --- argus-a202's ruling 1749 (from sa.skeptic 223): the rest of the text answer too ------
    # one_hop and keyword_recall read the whole index; they now drop what --as may not see, with
    # no count (a count would make hidden siblings observable). `visibility` stays unscoped.

    def whole_answer(self) -> tuple:
        shutil.copytree(self.tools, self.root / "vault" / "tools", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("tests", "__pycache__", "node_modules"))
        done = _pointing_run(self.root / "vault" / "tools" / "tropo-orient.py", "--task", self.ANCHOR,
                             "--as", "7b921d17", "--json", cwd=self.root)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout), done.stdout

    def test_a_denied_sibling_is_named_nowhere_in_one_hop(self):
        """The anchor under the parent every template-minted list carries, so the denied list
        is a sibling (part B's probe_one_hop_leak, now a test)."""
        anchor = self.root / "vault" / "files" / f"{self.ANCHOR}.md"
        text = anchor.read_text(encoding="utf-8")
        self.assertEqual(text.count("extraction_scope: ship\n"), 1, "fixture premise: one scope line")
        anchor.write_text(text.replace("extraction_scope: ship\n",
                                       'extraction_scope: ship\nmember_of:\n  - "2d5f9b04"\n'), encoding="utf-8")
        self.rebuild()
        before, _ = self.whole_answer()
        self.assertIn(self.DENIED, {node["uid"] for node in before["one_hop"]["nodes"]},
                      "fixture premise: before the re-install the denied list is a named sibling")
        self.reinstall()
        after, raw = self.whole_answer()
        siblings = {node["uid"] for node in after["one_hop"]["nodes"]}
        self.assertIn(self.SEEN, siblings, "a sibling the viewer may see was dropped too")
        self.assertNotIn(self.DENIED, json.dumps(after["one_hop"]))
        self.assertEqual(after["one_hop"]["total"], len(after["one_hop"]["nodes"]))
        self.assertNotIn("withheld", after["one_hop"], "a count makes hidden siblings observable")
        self.assert_nowhere(raw, self.DENIED, *self.WORDS)

    def test_a_denied_list_sharing_a_title_word_is_no_keyword_hit(self):
        """A denied working list titled with the anchor's own words (part B's
        probe_text_path_leak, now a test)."""
        hidden = "abcd0a51"
        data = template_list(self.root, hidden, self.OWNER, working=True, title="Planted anchor notes")
        list_rows.write_rows(data, [])
        self.rebuild()
        before, _ = self.whole_answer()
        self.assertIn(hidden, {hit["uid"] for hit in before["keyword_recall"]["hits"]},
                      "fixture premise: before the re-install the list is a keyword hit")
        self.reinstall()
        after, raw = self.whole_answer()
        recall = after["keyword_recall"]
        self.assertNotIn(hidden, {hit["uid"] for hit in recall["hits"]})
        self.assertEqual(recall["total"], len(recall["hits"]), "the count still includes the hidden hit")
        self.assert_nowhere(raw, hidden, "Planted anchor notes")


# ---------------------------------------------------------------------------
# AC9 — composed, in two clones.
# ---------------------------------------------------------------------------

class ComposedTwoClones(_PointingClones):
    """AC9. X is alice in clone one, Y is bob in clone two; they meet only through push and pull.
    Y's row on R is decided on what Y read, so it reads current until the world moves."""

    BOB_LIST = "11570b01"
    CALL = "defer the release note until C6 lands"
    REASON = "C4 builds on C6's merge"

    def setUp(self):
        super().setUp()
        (self.two.root / "vault" / "files" / f"{self.BOB_LIST}.md").write_text(
            f"---\nuid: '{self.BOB_LIST}'\ntype: list\ntitle: bob's working to-do\nowner: bob\n"
            f"list_kind: working\nlist_order: item_rank\ndata_path: vault/lists/{self.BOB_LIST}.jsonl\n"
            f"state: active\n---\n\n## Purpose\nY's working list.\n", encoding="utf-8")
        (self.two.root / "vault" / "lists" / f"{self.BOB_LIST}.jsonl").write_text("", encoding="utf-8")
        self.run_in(self.two, "tropo-list.py", "add", self.BOB_LIST, "--as", "bob", "--record", TASK,
                    "--text", "Y1")
        read = self.rows_of(self.two, self.BOB_LIST)[0]["item_basis"]
        self.run_in(self.two, "tropo-list.py", "set", self.BOB_LIST, "r1", "--as", "bob", "--basis", read,
                    "--field", "item_text=Y2")
        self.two.push("bob: a working list with a row on R, on what he read")
        self.one.pull()
        y_row = self.row(self.two.position("bob"))
        self.assertEqual(y_row["basis_state"], "current", y_row)          # the control

    def test_decision_reaches_the_other_clone(self):
        # X reads the row's basis, then records a decision on the row, passing what she read.
        self.run_in(self.one, "tropo-list.py", "set", LIST, "r1", "--as", "alice", "--field", "item_text=N2")
        read = self.rows_of(self.one, LIST)[0]["item_basis"]
        self.run_in(self.one, "tropo-list.py", "set", LIST, "r1", "--as", "alice", "--basis", read,
                    "--field", "item_status=waiting", "--decision", self.CALL, "--reason", self.REASON)
        self.one.push("alice: a decision on r1")
        self.two.pull()
        x_row = self.rows_of(self.two, LIST)[0]
        self.assertEqual(x_row["item_status"], "waiting", "fixture premise: the fetch delivered X's row")
        carried = [event for event in stream_lines(self.two.root)
                   if event.get("type") == "tropo.list.row_changed"
                   and (event.get("data") or {}).get("change_id") == x_row["item_change_id"]]
        self.assertEqual(len(carried), 1, "X's decision reached clone two on no event")
        self.assertEqual(carried[0]["data"].get("decision"),
                         {"call": self.CALL, "reason": self.REASON, "made_by": "alice"})
        decided = carried[0]["event_uid"]
        # Y's row on R reads stale, citing X's event.
        y_row = self.row(self.two.position("bob"))
        self.assertEqual(y_row["basis_state"], "stale", y_row)
        self.assertTrue(any(decided in change for change in y_row["basis_changes"]),
                        f"Y's stale mark does not cite X's decision {decided}: {y_row['basis_changes']}")
        # X's own row is never stale citing it, in either clone.
        for clone in (self.one, self.two):
            x_position = self.row(clone.position("alice"))
            self.assertEqual(x_position["basis_state"], "current", x_position)
            self.assertFalse(any(decided in change for change in x_position["basis_changes"]), x_position)
        # The packet in clone two resolves R, then lists both rows with their owners.
        block = self.rows_block(self.packet(self.two, TASK, "bob"), TASK)
        self.assertEqual(block["outcome"], "found", block)
        self.assertEqual([(row["owner"], row["list"], row["item_id"]) for row in block["rows"]],
                         [("alice", LIST, "r1"), ("bob", self.BOB_LIST, "r1")])
        self.assertEqual([row["basis_state"] for row in block["rows"]], ["current", "stale"])

    def test_ordinary_change_leaves_the_other_row_current(self):
        """An ordinary change by X, fetched, leaves Y's row current.

        The case that stays green under emit-removed, so it asserts no event of its own: only
        that the fetched change moved nothing on Y's row and clone two's bus holds no judgment."""
        self.run_in(self.one, "tropo-list.py", "set", LIST, "r1", "--as", "alice",
                    "--field", "item_text=N-ordinary")
        self.one.push("alice: an ordinary change to r1")
        self.two.pull()
        self.assertEqual(self.rows_of(self.two, LIST)[0]["item_text"], "N-ordinary",
                         "fixture premise: the fetch delivered X's change")
        self.assertEqual(list_rows.load_judgments(self.two.root), {"status": "ok", "events": []})
        y_row = self.row(self.two.position("bob"))
        self.assertEqual((y_row["basis_state"], y_row["basis_changes"]), ("current", []), y_row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
