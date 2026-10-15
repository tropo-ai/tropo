"""v1.102 slice f015ead18727 — record a work change once, read the working position everywhere.

Dev-spec f015ead18727 (argus-a198, locked), test-spec f01546e3a47e. Built by talos-t95.
One class per acceptance criterion. Every test runs in a STREAMS-MODE SURROGATE Studio
(the spec's four fixture rules: GIT_* scrubbed, cwd pinned, vault/tools on the path, and a
v2 cutover marker over planted evidence, as test_customer_event_bus.py does), never the
real bus. Rulings and decisions are written through the real door, tropo-judgement.py, so
a test reads what the product writes, not a hand-built event.

Run under both runners and read the count: 0 tests is empty, never OK.
    cd vault/tools && python3 -m unittest tests.test_v1102_slice_f015ead18727 -v
    cd vault/tools && python3 -m pytest -q tests/test_v1102_slice_f015ead18727.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import list_rows  # noqa: E402

try:
    from .test_customer_event_bus import AGENTS, _clean_env, make_studio, plant_v2_marker
except ImportError:
    from test_customer_event_bus import AGENTS, _clean_env, make_studio, plant_v2_marker

#: Tools the slice's gestures call, beyond the event-bus fixture's own four.
SLICE_TOOLS = ("tropo-judgement.py", "tropo-list.py", "tropo-rebuild-index.py",
               "tropo-render-roadmap.py", "tropo-lineage.py")

INBOX = "1b0c0001"
ENTITY = "e0e00001"
PLAN = "9a0a0001"
PROJECT = "9c0c0001"
TASK = "7a5c0001"
DEP = "dee90001"
LIST = "11570001"


def _front(uid: str, **fields) -> str:
    lines = [f"uid: '{uid}'"]
    for key, value in fields.items():
        if isinstance(value, list):
            lines.append(f"{key}:")
            lines.extend(f"  - \"{item}\"" for item in value)
        else:
            lines.append(f"{key}: {value}")
    return "---\n" + "\n".join(lines) + "\n---\n\nFixture record.\n"


class SurrogateStudio:
    """A streams-mode Studio in a temp folder with a small record graph:

        TASK --member_of--> PROJECT --member_of--> PLAN
                                    \\--member_of--> INBOX (the vault-entity's inbox project)
        TASK --depends_on (on the row)--> DEP
    """

    def __init__(self, base: Path, name: str = "studio", *, plant_marker: bool = True):
        """`plant_marker=False` leaves the v2 cutover to the caller: a GIT surrogate must mint
        its marker over committed evidence (the two-clone module does), because a planted
        all-zero baseline is refused in a Git work tree."""
        self.root = make_studio(base, name)
        for tool in SLICE_TOOLS:
            shutil.copy2(TOOLS / tool, self.root / "vault" / "tools" / tool)
        if plant_marker:
            plant_v2_marker(self.root)
        files = self.root / "vault" / "files"
        self.write(ENTITY, type="entity", subtype="vault-entity", state="active",
                   inbox_project=f"'{INBOX}'")
        self.write(INBOX, type="project", title="Inbox", status="active", state="active")
        self.write(PLAN, type="release-plan", title="Plan", status="locked", state="active")
        self.write(PROJECT, type="project", title="Project", status="active", state="active",
                   member_of=[PLAN, INBOX])
        self.write(TASK, type="task", title="Task", status="active", state="active",
                   owner="alice", requested_of="bob", member_of=[PROJECT],
                   target_release="'1.102.0'", modified="'2026-09-27'")
        self.write(DEP, type="task", title="Dependency", status="active", state="active")
        assert files.is_dir()

    def write(self, uid: str, **fields) -> Path:
        path = self.root / "vault" / "files" / f"{uid}.md"
        path.write_text(_front(uid, **fields), encoding="utf-8")
        return path

    def edit(self, uid: str, key: str, value: str) -> None:
        """Change one top-level scalar in a record's front matter, in place."""
        path = self.root / "vault" / "files" / f"{uid}.md"
        text = path.read_text(encoding="utf-8")
        head, sep, body = text[4:].partition("\n---\n")
        lines = head.splitlines()
        for i, line in enumerate(lines):
            if line.startswith(f"{key}:"):
                lines[i] = f"{key}: {value}"
                break
        else:
            lines.append(f"{key}: {value}")
        path.write_text("---\n" + "\n".join(lines) + "\n---\n" + body, encoding="utf-8")

    def working_list(self, uid: str = LIST, owner: str | None = "alice") -> Path:
        """A `list_kind: working` wrapper and its empty data file, as `tropo-list new` leaves them."""
        owner_line = f"owner: {owner}\n" if owner else ""
        (self.root / "vault" / "files" / f"{uid}.md").write_text(
            f"---\nuid: '{uid}'\ntype: list\ntitle: working to-do\n{owner_line}"
            f"list_kind: working\nlist_order: item_rank\ndata_path: vault/lists/{uid}.jsonl\n"
            f"state: active\n---\n\n## Purpose\nFixture working list.\n", encoding="utf-8")
        data = self.root / "vault" / "lists" / f"{uid}.jsonl"
        data.parent.mkdir(parents=True, exist_ok=True)
        data.write_text("", encoding="utf-8")
        return data

    def build_index(self) -> None:
        """A real full index, as a clone that has run `tropo-rebuild-index.py --apply` has."""
        for tool in ("tropo-generate-relations-header.py", "tropo-navblock-strip.py",
                     "tropo-generate-mint-registry.py"):
            shutil.copy2(TOOLS / tool, self.root / "vault" / "tools" / tool)
        templates = self.root / "vault" / "capsules" / "templates"
        templates.mkdir(parents=True, exist_ok=True)
        for name in ("task", "list"):
            shutil.copy2(TOOLS.parent / "capsules" / f"tropo-{name}.capsule.md",
                         self.root / "vault" / "capsules")
            shutil.copy2(TOOLS.parent / "capsules" / "templates" / f"{name}.template.md", templates)
        done = subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-rebuild-index.py"),
                        "--vault-path", str(self.root), "--apply", "--skip-rehydrate"],
                       cwd=self.root, capture_output=True, text=True, env=_clean_env(), timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        assert (self.root / "vault" / "00-index.sqlite").is_file(), "the surrogate index did not build"

    def tl(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        """tropo-list.py, the surrogate's own copy, as a subprocess (the production entry point)."""
        return subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-list.py"),
                               *args], cwd=self.root, capture_output=True, text=True,
                              env=env if env is not None else _clean_env(), timeout=300)

    def rows(self, uid: str = LIST) -> list:
        return list_rows.read_rows(self.root / "vault" / "lists" / f"{uid}.jsonl")

    def row_events(self) -> list:
        """Every tropo.list.row_changed event on the surrogate's bus, oldest first.

        By time, not file order: each writer has its own stream file, so three actors
        leave three files whose sorted names say nothing about which came first."""
        out = []
        streams = self.root / "vault" / "events" / "streams"
        for path in sorted(streams.glob("*.jsonl")) if streams.is_dir() else []:
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    event = json.loads(line)
                    if event.get("type") == "tropo.list.row_changed":
                        out.append(event)
        return sorted(out, key=lambda e: (e["data"].get("changed_at") or "", e.get("time") or ""))

    def judgement(self, gesture: str, work: str, *, as_agent: str = "alice") -> dict:
        args = [sys.executable, "-B", str(self.root / "vault" / "tools" / "tropo-judgement.py"),
                gesture, "--as", as_agent, "--work", work]
        args += (["--by", "mike", "--words", f"Ruled on {work}."] if gesture == "ruling"
                 else ["--call", f"call on {work}", "--reason", "fixture"])
        done = subprocess.run(args, cwd=self.root, capture_output=True, text=True,
                              env=_clean_env(), timeout=120)
        if done.returncode != 0:
            raise AssertionError(f"tropo-judgement {gesture} failed:\n{done.stdout}\n{done.stderr}")
        return json.loads(done.stdout.strip().splitlines()[-1])


class _Surrogate(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="v1102-slice-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = SurrogateStudio(self.tmp)
        self.root = self.studio.root
        self.row = {"item_id": "r1", "item_record": TASK, "item_text": "N1",
                    "item_depends_on": DEP}

    def token(self, row=None, source="write-time"):
        return list_rows.basis_token(self.root, row or self.row, source=source)


# ---------------------------------------------------------------------------
# AC2 — the basis token: the state tuple, the dependencies, the scoped judgment.
# ---------------------------------------------------------------------------

class BasisToken(_Surrogate):
    """A whole-file hash would also read "changed" after a status edit, so each case here
    is a PAIR: a change the token must see, beside one it must not."""

    def test_the_token_is_readable_and_names_what_it_covers(self):
        fields = list_rows.parse_basis(self.token())[1]
        self.assertEqual(fields["record"], TASK)
        self.assertEqual((fields["status"], fields["state"], fields["owner"], fields["assignee"]),
                         ("active", "active", "alice", "bob"))
        self.assertEqual(fields[f"dep.{DEP}"], "active/active")
        self.assertEqual(fields["judgment"], "none")

    def test_a_placement_or_a_modified_stamp_leaves_it_equal(self):
        before = self.token()
        self.studio.edit(TASK, "target_release", "'1.103.0'")
        self.studio.edit(TASK, "modified", "'2026-09-28'")
        after = self.token()
        self.assertEqual(list_rows.basis_diff(before, after), [])
        self.assertTrue(list_rows.same_basis(before, after))

    def test_a_status_state_owner_or_assignee_change_changes_it_and_is_named(self):
        for key, value, expect in (("status", "closed", "status: active -> closed"),
                                   ("state", "archived", "state: active -> archived"),
                                   ("owner", "carol", "owner: alice -> carol"),
                                   ("requested_of", "carol", "assignee: bob -> carol")):
            with self.subTest(key=key):
                before = self.token()
                self.studio.edit(TASK, key, value)
                self.assertIn(expect, list_rows.basis_diff(before, self.token()))
                self.studio.edit(TASK, key, {"status": "active", "state": "active",
                                             "owner": "alice", "requested_of": "bob"}[key])

    def test_a_dependency_closing_with_no_judgment_changes_it(self):
        before = self.token()
        self.studio.edit(DEP, "status", "done")
        self.assertEqual(list_rows.basis_diff(before, self.token()),
                         [f"dep.{DEP}: active/active -> done/active"])

    def test_a_ruling_on_the_parent_changes_it_and_a_decision_on_the_inbox_does_not(self):
        before = self.token()
        self.studio.judgement("decision", INBOX)
        self.assertEqual(list_rows.basis_diff(before, self.token()), [],
                         "a decision on the inbox project governs none of its 311 members")
        ruled = self.studio.judgement("ruling", PLAN)
        diff = list_rows.basis_diff(before, self.token())
        self.assertEqual(len(diff), 1, diff)
        self.assertTrue(diff[0].startswith("judgment: none -> "), diff)
        self.assertIn(ruled["event_uid"], diff[0])

    def test_a_member_of_cycle_is_visited_once_and_never_raised(self):
        self.studio.write(PLAN, type="release-plan", status="locked", state="active",
                          member_of=[TASK])
        scope = list_rows.judgment_scope(self.root, TASK, DEP)
        self.assertEqual(scope, [TASK, PROJECT, PLAN, DEP])

    def test_dependencies_normalise_to_governed_uids_and_row_ids_are_named(self):
        for stored in ([DEP, "r3"], json.dumps([DEP, "r3"]), f"[{DEP}, r3]", f"- {DEP}\n- r3",
                       f"waits on {DEP} and r3, then ship"):
            with self.subTest(stored=stored):
                self.assertEqual(list_rows.dependency_uids(stored), ([DEP], True))
        fields = list_rows.parse_basis(self.token(dict(self.row, item_depends_on=[DEP, "r3"])))[1]
        self.assertEqual(fields["dep.rows"], "not-covered")

    def _task_with_member_of(self, member_of_yaml: str) -> None:
        """Rewrite TASK with `member_of` spelled exactly as given (raw YAML lines)."""
        (self.root / "vault" / "files" / f"{TASK}.md").write_text(
            f"---\nuid: '{TASK}'\ntype: task\nstatus: active\nstate: active\nowner: alice\n"
            f"requested_of: bob\n{member_of_yaml}\n---\n\nFixture record.\n", encoding="utf-8")

    def test_every_yaml_spelling_of_member_of_gives_one_token_and_keeps_the_parent_ruling(self):
        # Metis G147's probe (events 803, 805): a flow list on the next line read as no
        # parents under a line scan, so a ruling on the parent read as "judgment none".
        ruled = self.studio.judgement("ruling", PROJECT)
        tokens = {}
        for name, spelling in (
                ("block", f'member_of:\n  - "{PROJECT}"'),
                ("block-unquoted", f"member_of:\n  - {PROJECT}"),
                ("flow-inline", f"member_of: [{PROJECT}]"),
                ("flow-next-line", f'member_of:\n  ["{PROJECT}"]'),
                ("quoted-scalar", f"member_of: '{PROJECT}'"),
                ("with-comment", f'member_of:  # grounded at mint\n  - "{PROJECT}"  # the project')):
            with self.subTest(form=name):
                self._task_with_member_of(spelling)
                tokens[name] = self.token()
                fields = list_rows.parse_basis(tokens[name])[1]
                self.assertEqual(fields["judgment"], ruled["event_uid"], f"{name}: parent ruling lost")
                self.assertEqual(fields["chain"], "complete")
        self.assertEqual(len(set(tokens.values())), 1, tokens)

    def test_a_chain_that_cannot_be_walked_is_named_never_complete(self):
        cases = {
            "missing": ([PROJECT, "9999abcd"], "missing:9999abcd"),
            "unreadable": ([PROJECT], f"unreadable:{PROJECT}"),
        }
        self.studio.write(PROJECT, type="project", status="active", state="active",
                          member_of=[PLAN, INBOX, "9999abcd"])
        self.assertEqual(list_rows.parse_basis(self.token())[1]["chain"], cases["missing"][1])
        (self.root / "vault" / "files" / f"{PROJECT}.md").write_text(
            "---\nuid: 9c0c0001\nmember_of: [unclosed\n---\n", encoding="utf-8")
        self.assertEqual(list_rows.parse_basis(self.token())[1]["chain"], cases["unreadable"][1])

    def test_a_chain_longer_than_the_walk_is_depth_limited(self):
        chain = [f"c0c0000{i}" for i in range(1, 7)]           # six levels above PLAN
        self.studio.write(PLAN, type="release-plan", status="locked", state="active", member_of=[chain[0]])
        for here, above in zip(chain, chain[1:] + [None]):
            self.studio.write(here, type="project", status="active", state="active",
                              **({"member_of": [above]} if above else {}))
        self.assertEqual(list_rows.parse_basis(self.token())[1]["chain"], "depth-limited")

    def test_a_row_without_a_record_has_basis_none(self):
        self.assertEqual(self.token({"item_id": "r2", "item_text": "no record"}), "none")

    def test_unreadable_streams_read_unavailable_never_none(self):
        stream = self.root / "vault" / "events" / "streams" / "0000000000000bad.jsonl"
        stream.parent.mkdir(parents=True, exist_ok=True)
        stream.write_text('{"type": "tropo.ruling.recorded", torn\n', encoding="utf-8")
        self.assertEqual(list_rows.parse_basis(self.token())[1]["judgment"], "unavailable")


# ---------------------------------------------------------------------------
# AC11 (the field half) — the three new row fields are the tool's own.
# ---------------------------------------------------------------------------

class ToolWrittenFields(unittest.TestCase):
    def test_the_three_fields_are_row_fields_and_tool_written(self):
        for name in ("item_basis", "item_changed_at", "item_change_id", "item_change_context"):
            with self.subTest(name=name):
                self.assertIn(name, list_rows.ROW_FIELDS)
                self.assertIn(name, list_rows.TOOL_WRITTEN_ROW_FIELDS)

    def test_a_caller_supplying_one_is_refused_by_name(self):
        for name in ("item_basis", "item_changed_at", "item_change_id", "item_change_context"):
            with self.subTest(name=name):
                with self.assertRaises(list_rows.ListRowError) as caught:
                    list_rows.validate_row({"item_id": "r1", name: "typed"})
                self.assertIn(name, str(caught.exception))


# ---------------------------------------------------------------------------
# Step 2 — the gesture writes one attributable event (AC1, AC3, AC4, AC5, AC11).
# Every call below is tropo-list.py itself, as a subprocess, in the surrogate.
# ---------------------------------------------------------------------------

class _Gestures(_Surrogate):
    def setUp(self):
        super().setUp()
        self.studio.working_list()

    def ok(self, *args, env=None) -> subprocess.CompletedProcess:
        done = self.studio.tl(*args, env=env)
        self.assertEqual(done.returncode, 0, f"{args}\n{done.stdout}\n{done.stderr}")
        return done

    def add_task_row(self, text="N1"):
        return self.ok("add", LIST, "--as", "alice", "--record", TASK, "--text", text,
                       "--field", f"item_depends_on={DEP}")


class RowChangeEvent(_Gestures):
    """AC1. "One event per call" is also what an emit-always writer gives, and "no second
    event" is also what a coarse identity gives, so the tests pin both edges."""

    def test_each_altering_gesture_writes_exactly_one_event_with_a_new_change_id(self):
        self.add_task_row()
        self.ok("set", LIST, "r1", "--as", "alice", "--field", "item_text=N2")
        self.ok("rank", LIST, "r1", "--as", "alice", "--to", "1")      # rank 1 from none: a change
        self.ok("done", LIST, "r1", "--as", "alice")
        events = self.studio.row_events()
        self.assertEqual(len(events), 4, [e["data"] for e in events])
        ids = [e["data"]["change_id"] for e in events]
        self.assertEqual(len(set(ids)), 4, ids)
        self.assertEqual(ids[-1], self.studio.rows()[0]["item_change_id"])
        self.assertEqual([e["data"]["next"] for e in events], ["N1", "N2", "N2", "N2"])
        self.assertEqual(events[-1]["data"]["status"], "done")

    def test_two_different_changes_within_one_second_write_two_events(self):
        # B, then A, then B again: the third change's fields equal the first's, so only a
        # time finer than the second keeps their identities apart.
        self.add_task_row("A")
        for text in ("B", "A", "B"):
            self.ok("set", LIST, "r1", "--as", "alice", "--field", f"item_text={text}")
        ids = [e["data"]["change_id"] for e in self.studio.row_events()]
        self.assertEqual(len(ids), 4)
        self.assertEqual(len(set(ids)), 4, f"two changes shared an identity: {ids}")

    def test_a_set_that_alters_nothing_writes_no_event_when_its_change_is_recorded(self):
        self.add_task_row()
        before = len(self.studio.row_events())
        done = self.ok("set", LIST, "r1", "--as", "alice", "--field", "item_text=N1")
        self.assertEqual(len(self.studio.row_events()), before)
        self.assertIn("already recorded", done.stdout)

    def test_a_row_names_its_record_as_work_and_a_row_without_one_still_writes_the_event(self):
        self.add_task_row()
        self.ok("add", LIST, "--as", "alice", "--text", "plain row, no record")
        with_record, plain = self.studio.row_events()
        self.assertEqual(with_record["data"]["work"], TASK)
        self.assertNotIn("work", plain["data"])
        self.assertEqual(plain["data"]["basis"], "none")


class PreparedUpdate(_Gestures):
    """AC3. A warning printed on every write would pass a presence check, so an equal basis
    must print NOTHING and a stale one must name the exact field."""

    def test_an_equal_basis_prints_nothing_and_records_no_conflict(self):
        self.add_task_row()
        read = self.studio.rows()[0]["item_basis"]
        done = self.ok("set", LIST, "r1", "--as", "alice", "--basis", read, "--field", "item_text=N2")
        # The basis warning, not any warning: this surrogate has no index, so the rows
        # refresh warns on every write, which is AC5's business and not this criterion's.
        self.assertNotIn("no longer current", done.stderr)
        event = self.studio.row_events()[-1]
        self.assertNotIn("conflict", event["data"])
        self.assertTrue(event["data"]["basis"].startswith("agent:"), event["data"]["basis"])

    def test_a_stale_basis_warns_naming_each_change_and_the_newer_ruling_and_exits_0(self):
        self.add_task_row()
        read = self.studio.rows()[0]["item_basis"]
        self.studio.edit(TASK, "status", "closed")
        ruled = self.studio.judgement("ruling", PLAN, as_agent="bob")
        done = self.ok("set", LIST, "r1", "--as", "alice", "--basis", read, "--field", "item_text=N2")
        self.assertIn("status: active -> closed", done.stderr)
        self.assertIn(ruled["event_uid"], done.stderr)
        self.assertIn("by mike", done.stderr)            # the ruling's author, from the event
        data = self.studio.row_events()[-1]["data"]
        self.assertIn("conflict", data, "the event does not record the conflict the warning named")
        conflict = data["conflict"]
        self.assertEqual(conflict["passed"], read)
        self.assertIn("status: active -> closed", conflict["changed"])
        # What the agent acted on is what it READ, so the row now reads stale against the world.
        self.assertFalse(list_rows.same_basis(self.studio.rows()[0]["item_basis"],
                                              self.token(self.studio.rows()[0])))

    def test_without_basis_the_token_carries_write_time(self):
        self.add_task_row()
        self.assertTrue(self.studio.rows()[0]["item_basis"].startswith("write-time:"))


class RetryIdentity(_Gestures):
    """AC4. A tool that never emits also shows "no duplicate", so the re-send must first be
    seen to emit exactly one event carrying the ORIGINAL identity."""

    def test_a_lost_event_is_re_sent_once_with_its_original_change_id_and_time(self):
        self.add_task_row()
        door = self.root / "vault" / "tools" / "tropo-emit-event.py"
        hidden = door.with_suffix(".away")
        door.rename(hidden)                               # the emit fails after the row lands
        lost = self.studio.tl("set", LIST, "r1", "--as", "alice", "--field", "item_text=N2")
        hidden.rename(door)
        self.assertEqual(lost.returncode, 3, lost.stdout + lost.stderr)
        self.assertIn("row written, event NOT recorded", lost.stderr)
        self.assertIn(f"tropo-list.py set {LIST} r1 --as alice", lost.stderr)
        row = self.studio.rows()[0]
        self.assertEqual(row["item_text"], "N2", "the row write must stand")
        self.assertEqual(len(self.studio.row_events()), 1)

        resent = self.ok("set", LIST, "r1", "--as", "alice")          # the printed re-send
        self.assertIn("re-sent", resent.stdout)
        events = self.studio.row_events()
        self.assertEqual(len(events), 2)
        self.assertEqual((events[-1]["data"]["change_id"], events[-1]["data"]["changed_at"]),
                         (row["item_change_id"], row["item_changed_at"]))

        again = self.ok("set", LIST, "r1", "--as", "alice")
        self.assertEqual(len(self.studio.row_events()), 2)
        self.assertIn("already recorded", again.stdout)

    def test_a_stale_update_whose_event_was_lost_re_sends_what_the_write_knew(self):
        """Metis G147's probe 811, routed by Argus A199 (1585): the re-send must carry the
        ORIGINAL write's conflict and provenance, never a reconstruction against later state."""
        self.add_task_row()
        read = self.studio.rows()[0]["item_basis"]
        self.studio.edit(TASK, "status", "closed")
        self.studio.judgement("ruling", PLAN)
        door = self.root / "vault" / "tools" / "tropo-emit-event.py"
        hidden = door.with_suffix(".away")
        door.rename(hidden)
        lost = self.studio.tl("set", LIST, "r1", "--as", "alice", "--basis", read, "--field", "item_text=N2")
        hidden.rename(door)
        self.assertEqual(lost.returncode, 3, lost.stdout + lost.stderr)
        self.assertIn("status: active -> closed", lost.stderr)
        self.studio.edit(TASK, "owner", "carol")               # the world moves AFTER the write
        self.ok("set", LIST, "r1", "--as", "alice")             # the printed re-send
        data = self.studio.row_events()[-1]["data"]
        self.assertIn("conflict", data, "the re-send dropped the conflict the write recorded")
        self.assertEqual(data["conflict"]["passed"], read)
        self.assertIn("status: active -> closed", data["conflict"]["changed"])
        self.assertTrue(any(c.startswith("judgment: none -> ") for c in data["conflict"]["changed"]))
        self.assertFalse(any(c.startswith("owner:") for c in data["conflict"]["changed"]),
                         "the conflict was reconstructed against later state")
        self.assertEqual(data["actor_source"], "as")

    def test_a_re_send_by_another_agent_is_refused_rather_than_misattributed(self):
        self.add_task_row()
        door = self.root / "vault" / "tools" / "tropo-emit-event.py"
        hidden = door.with_suffix(".away")
        door.rename(hidden)
        self.studio.tl("set", LIST, "r1", "--as", "alice", "--field", "item_text=N2")
        hidden.rename(door)
        other = self.studio.tl("set", LIST, "r1", "--as", "bob")
        self.assertEqual(other.returncode, 3, other.stdout + other.stderr)
        self.assertIn("made by alice", other.stderr)
        self.assertEqual(len(self.studio.row_events()), 1, "bob must not emit alice's change")
        self.ok("set", LIST, "r1", "--as", "alice")
        self.assertEqual(len(self.studio.row_events()), 2)

    def test_the_search_reads_the_stream_files_not_an_index(self):
        self.add_task_row()
        index = self.root / "vault" / "events" / "00-events-index.sqlite"
        if index.exists():
            index.unlink()
        done = self.ok("set", LIST, "r1", "--as", "alice")
        self.assertIn("already recorded", done.stdout)
        self.assertEqual(len(self.studio.row_events()), 1)


class RowsIndexFresh(_Gestures):
    """AC5. Reading the list file would also show the change, so the test reads the index
    table's own column."""

    def setUp(self):
        super().setUp()
        self.studio.build_index()

    def status_in_index(self):
        import sqlite3
        with sqlite3.connect(self.root / "vault" / "00-index.sqlite") as conn:
            return conn.execute("SELECT item_status FROM list_rows WHERE list_uid = ? AND item_id = 'r1'",
                                (LIST,)).fetchone()

    def test_after_done_the_index_shows_the_new_status_without_a_full_rebuild(self):
        self.add_task_row()
        self.ok("done", LIST, "r1", "--as", "alice")
        self.assertEqual(self.status_in_index(), ("done",))

    def test_a_refresh_failure_warns_and_never_undoes_the_write(self):
        self.add_task_row()
        (self.root / "vault" / "tools" / "tropo-rebuild-index.py").unlink()
        done = self.ok("done", LIST, "r1", "--as", "alice")
        self.assertIn("rows index not refreshed", done.stderr)
        self.assertEqual(self.studio.rows()[0]["item_status"], "done")


class Registration(_Gestures):
    """AC11. A registry-only test passes with the capsule stale, so both are read; a test
    that only checks the tool writes a field passes with --field accepted, so a hand-typed
    one is passed and must be refused."""

    def test_the_type_is_registered_and_declared_in_the_events_capsule(self):
        from lib import event_types
        self.assertTrue(event_types.is_registered("tropo.list.row_changed"))
        self.assertEqual(event_types.obligation("tropo.list.row_changed"), event_types.OPTIONAL)
        capsule = (TOOLS.parent / "capsules" / "tropo-events.capsule.md").read_text(encoding="utf-8")
        self.assertIn("**`tropo.list.row_changed`**", capsule)
        self.assertIn("vault/tools/tropo-list.py", capsule)

    def test_a_hand_typed_tool_field_is_refused_by_name(self):
        self.add_task_row()
        for name in ("item_basis", "item_changed_at", "item_change_id", "item_change_context"):
            with self.subTest(name=name):
                done = self.studio.tl("set", LIST, "r1", "--as", "alice", "--field", f"{name}=typed")
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(name, done.stdout + done.stderr)

    def test_the_actor_resolves_from_as_then_env_then_the_list_owner(self):
        self.add_task_row()
        self.ok("set", LIST, "r1", "--as", "bob", "--field", "item_text=by as")
        self.ok("set", LIST, "r1", "--field", "item_text=by env", env=_clean_env(TROPO_AGENT="carol"))
        self.ok("set", LIST, "r1", "--field", "item_text=by owner")
        events = self.studio.row_events()[-3:]
        self.assertEqual([e["data"]["actor_source"] for e in events], ["as", "env", "list-owner"])
        self.assertEqual([e["source"] for e in events], ["/agents/bob", "/agents/carol", "/agents/alice"])

    def test_an_unresolvable_actor_never_emits_as_unknown(self):
        self.studio.working_list(uid="11570002", owner=None)
        done = self.studio.tl("add", "11570002", "--text", "nobody's row")
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertIn("event NOT recorded", done.stderr)
        # The tool's own refusal, not the door's: "unknown" would ALSO fail at the door
        # and exit 3, so without this line an emit-as-unknown writer passes this test.
        self.assertIn("no actor", done.stderr)
        self.assertEqual(self.studio.row_events(), [])
        self.assertEqual(len(self.studio.rows("11570002")), 1, "the row write stands")


# ---------------------------------------------------------------------------
# Step 3 — the one position reader (AC6).
# ---------------------------------------------------------------------------

class OpenPosition(_Gestures):
    """AC6 as ruled by argus-a198 (evt_b51c083be28ac6fe_00001573): judgments are read from
    the committed stream files, so deleting the events index changes nothing, and streams
    that cannot be read give `unconfirmed`, never `current` — the one forbidden state."""

    def position(self, **kw):
        return list_rows.open_position(self.root, "alice", **kw)

    def only_row(self):
        rows = self.position()["rows"]
        self.assertEqual(len(rows), 1, rows)
        return rows[0]

    def add_with_read_basis(self, text="N1"):
        """Add, then set with the basis the agent just read: an `agent:` basis."""
        self.add_task_row(text)
        read = self.studio.rows()[0]["item_basis"]
        self.ok("set", LIST, "r1", "--as", "alice", "--basis", read, "--field", f"item_text={text}+")

    def test_an_agent_basis_equal_to_the_world_reads_current_with_its_provenance(self):
        self.add_with_read_basis()
        row = self.only_row()
        self.assertEqual(row["basis_state"], "current", row)
        prov = row["provenance"]
        self.assertEqual(prov["state"], "recorded")
        self.assertEqual(prov["author"], "alice")
        self.assertEqual(prov["change_id"], self.studio.rows()[0]["item_change_id"])
        self.assertTrue(prov["event"] and prov["time"])

    def test_a_write_time_basis_is_unconfirmed_even_when_the_world_matches(self):
        self.add_task_row()
        self.assertEqual(self.only_row()["basis_state"], "unconfirmed")

    def _unconfirmed_dependency(self, unreadable):
        dependency = self.root / "vault" / "files" / f"{DEP}.md"
        if unreadable:
            dependency.write_text("---\nuid: [torn\n---\n", encoding="utf-8")
        else:
            dependency.unlink()
        self.add_with_read_basis()
        row = self.only_row()
        self.assertEqual(row["basis_state"], "unconfirmed", row)
        self.assertIn(f"dep.{DEP}={'unreadable' if unreadable else 'missing'}",
                      " ".join(row["basis_changes"]))

    def test_a_missing_required_dependency_cannot_confirm_the_basis(self):
        self._unconfirmed_dependency(False)

    def test_an_unreadable_required_dependency_cannot_confirm_the_basis(self):
        self._unconfirmed_dependency(True)

    def test_losing_a_dependency_is_unknown_not_a_fabricated_status_change(self):
        self.add_with_read_basis()
        (self.root / "vault" / "files" / f"{DEP}.md").unlink()
        self.assertEqual(self.only_row()["basis_state"], "unconfirmed")

    def test_a_readable_ruling_stays_visible_beside_an_unreadable_dependency(self):
        self.add_with_read_basis()
        (self.root / "vault" / "files" / f"{DEP}.md").write_text("---\nuid: [torn\n---\n")
        ruled = self.studio.judgement("ruling", PLAN)
        row = self.only_row()
        self.assertEqual(row["basis_state"], "stale", row)
        self.assertIn(ruled["event_uid"], " ".join(row["basis_changes"]))
        self.assertIn(f"dep.{DEP}=unreadable", " ".join(row["basis_changes"]))

    def test_an_unreadable_primary_record_does_not_fabricate_changed_fields(self):
        self.add_with_read_basis()
        (self.root / "vault" / "files" / f"{TASK}.md").write_text("---\nuid: [torn\n---\n")
        self.assertEqual(self.only_row()["basis_state"], "unconfirmed")

    def test_losing_parent_scope_does_not_fabricate_a_removed_ruling(self):
        self.studio.judgement("ruling", PLAN)
        self.add_with_read_basis()
        self.assertEqual(self.only_row()["basis_state"], "current")
        for uid in (TASK, PROJECT):
            with self.subTest(unreadable=uid):
                path = self.root / "vault" / "files" / f"{uid}.md"
                original = path.read_text()
                path.write_text("---\nuid: [torn\n---\n")
                try:
                    row = self.only_row()
                    self.assertEqual(row["basis_state"], "unconfirmed", row)
                    self.assertFalse(any(c.startswith("judgment:") for c in row["basis_changes"]), row)
                finally:
                    path.write_text(original)

    def test_an_older_surviving_ruling_is_not_a_change_when_parent_scope_is_lost(self):
        self.studio.judgement("ruling", TASK)
        self.studio.judgement("ruling", PLAN)
        self.add_with_read_basis()
        self.assertEqual(self.only_row()["basis_state"], "current")
        (self.root / "vault" / "files" / f"{PROJECT}.md").write_text("---\nuid: [torn\n---\n")
        row = self.only_row()
        self.assertEqual(row["basis_state"], "unconfirmed", row)
        self.assertFalse(any(c.startswith("judgment:") for c in row["basis_changes"]), row)

    def test_a_newer_readable_ruling_stays_stale_when_parent_scope_is_lost(self):
        self.studio.judgement("ruling", PLAN)
        self.add_with_read_basis()
        (self.root / "vault" / "files" / f"{PROJECT}.md").write_text("---\nuid: [torn\n---\n")
        ruling = self.studio.judgement("ruling", TASK)
        row = self.only_row()
        self.assertEqual(row["basis_state"], "stale", row)
        self.assertIn(ruling["event_uid"], " ".join(row["basis_changes"]))
        self.assertIn(f"chain=unreadable:{PROJECT}", " ".join(row["basis_changes"]))

    def test_a_first_readable_ruling_stays_stale_when_parent_scope_is_lost(self):
        self.add_with_read_basis()
        self.assertIn("judgment=none", self.only_row()["basis_now"])
        (self.root / "vault" / "files" / f"{PROJECT}.md").write_text("---\nuid: [torn\n---\n")
        ruling = self.studio.judgement("ruling", TASK)
        row = self.only_row()
        self.assertEqual(row["basis_state"], "stale", row)
        self.assertIn(ruling["event_uid"], " ".join(row["basis_changes"]))
        self.assertIn(f"chain=unreadable:{PROJECT}", " ".join(row["basis_changes"]))

    def test_a_readable_status_change_stays_stale_when_parent_scope_is_lost(self):
        self.studio.judgement("ruling", PLAN)
        self.add_with_read_basis()
        (self.root / "vault" / "files" / f"{PROJECT}.md").write_text("---\nuid: [torn\n---\n")
        self.studio.edit(TASK, "status", "blocked")
        row = self.only_row()
        self.assertEqual(row["basis_state"], "stale", row)
        self.assertIn("status: active -> blocked", row["basis_changes"])
        self.assertFalse(any(c.startswith("judgment:") for c in row["basis_changes"]), row)

    def test_a_status_change_or_a_parent_ruling_reads_stale_and_names_it(self):
        self.add_with_read_basis()
        self.studio.edit(TASK, "status", "blocked")
        row = self.only_row()
        self.assertEqual(row["basis_state"], "stale")
        self.assertIn("status: active -> blocked", row["basis_changes"])
        self.studio.edit(TASK, "status", "active")
        self.studio.judgement("ruling", PLAN)
        self.assertEqual(self.only_row()["basis_state"], "stale")

    def test_the_events_index_deleted_changes_nothing(self):
        self.add_with_read_basis()
        index = self.root / "vault" / "events" / "00-events-index.sqlite"
        if index.exists():
            index.unlink()
        self.assertEqual(self.only_row()["basis_state"], "current")

    def test_unreadable_streams_are_unconfirmed(self):
        """AC6's control as amended 2026-09-27 (Argus A198, evt_b51c083be28ac6fe_00001584):
        with the streams unreadable, never current."""
        self.add_with_read_basis()
        self.assertEqual(self.only_row()["basis_state"], "current")        # the control
        torn = self.root / "vault" / "events" / "streams" / "00000000000000ff.jsonl"
        torn.write_text('{"type": "tropo.ruling.recorded", "data": {torn\n', encoding="utf-8")
        row = self.only_row()
        self.assertEqual(row["basis_state"], "unconfirmed", row)
        self.assertIn("judgment=unavailable", " ".join(row["basis_changes"]))

    def test_a_row_whose_record_closed_stays_listed_and_is_marked(self):
        self.add_task_row()
        self.studio.edit(TASK, "state", "archived")
        row = self.only_row()
        self.assertTrue(row["record_closed"])
        self.assertEqual(row["item_id"], "r1")

    def test_only_unfinished_rows_in_rank_order_with_the_cut_stated(self):
        for text in ("first", "second", "third"):
            self.ok("add", LIST, "--as", "alice", "--text", text)
        self.ok("rank", LIST, "r3", "--as", "alice", "--to", "1")
        self.ok("done", LIST, "r2", "--as", "alice")
        position = self.position(cap=1)
        self.assertEqual((position["open_count"], position["omitted"]), (2, 1))
        self.assertEqual([r["item_id"] for r in position["rows"]], ["r3"])

    def test_a_row_without_a_record_has_no_basis_state_and_a_changed_row_without_its_event_says_so(self):
        self.ok("add", LIST, "--as", "alice", "--text", "plain")
        row = self.only_row()
        self.assertEqual((row["basis_state"], row["provenance"]["state"]), ("none", "recorded"))
        for stream in (self.root / "vault" / "events" / "streams").glob("*.jsonl"):
            stream.write_text("", encoding="utf-8")                 # the event lost
        self.assertEqual(self.only_row()["provenance"]["state"], "unrecorded change")

    def test_absent_and_unreadable_are_different_outcomes(self):
        self.assertEqual(list_rows.open_position(self.root, "carol")["outcome"], "absent")
        (self.root / "vault" / "lists" / f"{LIST}.jsonl").write_text("{torn\n", encoding="utf-8")
        position = self.position()
        self.assertEqual(position["outcome"], "unreadable")
        self.assertTrue(position["reason"])


# ---------------------------------------------------------------------------
# Step 3 — the boot block (AC7), through the real boot CLI in the orient fixture.
# ---------------------------------------------------------------------------

# BootFixture imports through the vault.tools package, so the Studio root must be
# importable when this module runs from vault/tools (the spec's own command).
if str(TOOLS.parents[1]) not in sys.path:
    sys.path.insert(0, str(TOOLS.parents[1]))
try:
    from .test_orient_adoption import BootFixture
except ImportError:
    from test_orient_adoption import BootFixture


class BootBlock(BootFixture):
    """AC7. A block present only in the full packet passes a full-packet test, so these read
    the BOUNDED view, which is what boot reads."""

    LIST_UID = "abcd0f01"

    def working_rows(self, count):
        (self.root / "vault" / "files" / f"{self.LIST_UID}.md").write_text(
            f"---\nuid: {self.LIST_UID}\ntitle: sage working to-do\ntype: list\nstatus: active\n"
            f"state: active\nowner: sage\nlist_kind: working\nlist_order: item_rank\n"
            f"data_path: vault/lists/{self.LIST_UID}.jsonl\n---\n\n## Purpose\nFixture.\n",
            encoding="utf-8")
        rows = [{"item_id": f"r{i}", "item_rank": i, "item_text": f"next action {i}"} for i in range(1, count + 1)]
        rows[0]["item_record"] = "abcd0001"
        list_rows.write_rows(self.root / "vault" / "lists" / f"{self.LIST_UID}.jsonl", rows)
        self.command("tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply", "--skip-rehydrate")

    def bounded(self):
        result = self.command("tropo-orient.py", "--root", str(self.root), "--boot", "--as", "sage",
                              "--generation", "G1", "--packet", "--bounded")
        return json.loads(result.stdout)

    def test_the_bounded_view_carries_the_position_capped_at_20_with_the_cut_stated(self):
        self.working_rows(25)
        packet = self.bounded()
        block = packet["evidence"]["current_boot"].get("working_position")
        self.assertIsInstance(block, dict, "the bounded view (what boot reads) carries no working position")
        self.assertEqual(block["outcome"], "found")
        self.assertEqual((block["open_count"], len(block["rows"]), block["omitted"]), (25, 20, 5))
        self.assertIn("5 more unfinished row(s) not shown", block["cut"])
        self.assertEqual([r["item_id"] for r in block["rows"][:3]], ["r1", "r2", "r3"])
        self.assertEqual(block["rows"][0]["record"]["status"], "active")
        self.assertEqual(packet["view"]["current_boot"]["working_position_returned"], 20)
        self.assertNotIn("basis_now", block["rows"][0], "the bounded view withholds the tokens")

    def test_the_full_packet_carries_the_same_rows_with_their_tokens(self):
        self.working_rows(3)
        full = self.boot()["evidence"]["current_boot"]["working_position"]
        self.assertEqual([r["item_id"] for r in full["rows"]], ["r1", "r2", "r3"])
        self.assertIn("basis_now", full["rows"][0])

    def test_an_agent_with_no_working_list_reads_absent_never_an_empty_found(self):
        block = self.bounded()["evidence"]["current_boot"]["working_position"]
        self.assertEqual((block["outcome"], block["rows"]), ("absent", []))


# ---------------------------------------------------------------------------
# Step 4 — the work page (AC8), rendered on read.
# ---------------------------------------------------------------------------

class WorkView(BootFixture):
    """AC8. An empty section is what both "nothing open" and "the list could not be read"
    produce, so a list is made unreadable and must read unavailable; and the page's folder is
    put under git to prove the page itself is never committed while its .gitignore is."""

    LIST_UID = "abcd0f02"

    def setUp(self):
        super().setUp()
        (self.root / "vault" / "files" / f"{self.LIST_UID}.md").write_text(
            f"---\nuid: {self.LIST_UID}\ntitle: sage working to-do\ntype: list\nstatus: active\n"
            f"state: active\nowner: sage\nlist_kind: working\nlist_order: item_rank\n"
            f"data_path: vault/lists/{self.LIST_UID}.jsonl\n---\n\n## Purpose\nFixture.\n", encoding="utf-8")
        list_rows.write_rows(self.root / "vault" / "lists" / f"{self.LIST_UID}.jsonl", [
            {"item_id": "r1", "item_rank": 1, "item_text": "quartz next step", "item_record": "abcd0001"},
            {"item_id": "r2", "item_rank": 2, "item_text": "plain next step"},
            {"item_id": "r3", "item_rank": 3, "item_text": "finished step", "item_status": "done"},
        ])
        for slug in ("ghost", "brok"):                       # two more live agents
            lineage = self.root / "agents" / slug / "lineage.jsonl"
            lineage.parent.mkdir(parents=True, exist_ok=True)
            lineage.write_text(json.dumps({"t": "born", "gen": "G1", "at": "2026-09-27T00:00:00Z",
                                           "by": "fixture"}) + "\n", encoding="utf-8")
        (self.root / "vault" / "files" / "abcd0f03.md").write_text(
            "---\nuid: abcd0f03\ntitle: brok working to-do\ntype: list\nstatus: active\nstate: active\n"
            "owner: brok\nlist_kind: working\ndata_path: vault/lists/abcd0f03.jsonl\n---\n", encoding="utf-8")
        (self.root / "vault" / "lists" / "abcd0f03.jsonl").write_text("{torn\n", encoding="utf-8")
        self.command("tropo-rebuild-index.py", "--vault-path", str(self.root), "--apply", "--skip-rehydrate")
        self.roadmap = self.root / "boards" / "roadmap.html"
        self.roadmap.parent.mkdir(parents=True, exist_ok=True)
        self.roadmap.write_text("<p>the release board, rendered earlier</p>\n", encoding="utf-8")

    def page(self, *extra) -> str:
        self.env = {k: v for k, v in self.env.items() if k != "TROPO_AGENT"}
        self.command("tropo-render-roadmap.py", "--studio-root", str(self.root), "--definition", "work-view", *extra)
        page = self.root / "boards" / "local" / "work.html"
        self.assertTrue(page.is_file(), "the work view did not land at boards/local/work.html")
        return page.read_text(encoding="utf-8")

    def test_each_active_agents_unfinished_rows_render_on_read_with_sources_and_time(self):
        page = self.page("--as", "sage")
        self.assertIn("quartz next step", page)
        self.assertIn("plain next step", page)
        self.assertNotIn("finished step", page)
        self.assertIn("Scoped quartz work", page, "the record, read live through the viewer projection as sage")
        self.assertIn("Sources:", page)
        self.assertIn("Rendered ", page)

    def test_an_unreadable_list_reads_unavailable_and_a_missing_one_reads_absent(self):
        page = self.page("--as", "sage")
        self.assertIn("brok", page)
        self.assertIn("UNAVAILABLE", page)
        self.assertIn("ghost", page)
        self.assertIn("no working list", page)

    def test_the_page_commits_and_the_roadmap_is_not_rewritten(self):
        """AC8 said the page is never committed; Mike's ruling of 2026-10-01 (task f01523e2dd0a) reversed it: the
        reading surface commits and syncs like every other board, and only this machine's working state stays out
        of git. The roadmap is still never rewritten by a work-view render. The full ignore matrix is
        test_boards_portable_f01523e2dd0a."""
        import hashlib
        before = hashlib.sha256(self.roadmap.read_bytes()).hexdigest()
        self.command("tropo-render-roadmap.py", "--studio-root", str(self.root), "--definition", "work-view",
                     "--as", "sage")
        self.assertEqual(hashlib.sha256(self.roadmap.read_bytes()).hexdigest(), before,
                         "rendering the work view rewrote boards/roadmap.html")
        ignore = self.root / "boards" / "local" / ".gitignore"
        self.assertTrue(ignore.is_file(), "boards/local/.gitignore was not written")
        self.assertNotEqual(ignore.read_text(), "*\n!.gitignore\n", "the page is still ignored whole")
        env = {k: v for k, v in self.env.items() if not k.startswith("GIT_")}
        git = lambda *a: subprocess.run(["git", "-C", str(self.root), *a], capture_output=True, text=True, env=env)
        for args in (("init", "-q"), ("config", "user.name", "fixture"), ("config", "user.email", "f@example.invalid"),
                     ("add", "-A"), ("commit", "-qm", "fixture")):
            self.assertEqual(git(*args).returncode, 0, args)
        self.assertEqual(set(git("ls-files", "boards/local").stdout.split()),
                         {"boards/local/.gitignore", "boards/local/work.html"})
        self.assertEqual(git("check-ignore", "-q", "boards/local/work.html").returncode, 1)

    def test_without_a_viewer_record_facts_are_withheld(self):
        page = self.page()
        self.assertNotIn("quartz next step", page)
        self.assertNotIn("Scoped quartz work", page)
        self.assertNotIn(self.LIST_UID, page)
        self.assertNotIn("abcd0f03", page)
        self.assertIn("Working-list contents and record facts withheld", page)
        self.assertIn("Sources:", page)

    def _render_visible(self, allowed):
        import importlib.util
        spec = importlib.util.spec_from_file_location("_scoped_page", TOOLS / "tropo-render-roadmap.py")
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        asked = set()
        class ScopedViewer(tool.ViewerContext):
            def __init__(self):
                self.as_agent, self.why_unresolved = "sage", None
            def visible(self, uids):
                asked.update(uids)
                return allowed(set(uids))
        body = tool.render_whats_next(tool.WORK_VIEW_DEFINITION["sections"][0], self.root,
                                     self.root / "boards" / "local", ScopedViewer())
        return body, asked

    def _changed_record_and_dependency(self):
        dependency = self.root / "vault" / "files" / f"{DEP}.md"
        dependency.write_text(_front(DEP, type="task", status="active", state="active"))
        data = self.root / "vault" / "lists" / f"{self.LIST_UID}.jsonl"
        rows = list_rows.read_rows(data)
        rows[0]["item_depends_on"] = DEP
        rows[0]["item_basis"] = list_rows.basis_token(self.root, rows[0], source="agent")
        list_rows.write_rows(data, rows)
        for path, new_status in ((self.root / "vault" / "files" / "abcd0001.md", "blocked"),
                                 (dependency, "closed")):
            text = path.read_text()
            self.assertEqual(text.count("status: active"), 1)
            path.write_text(text.replace("status: active", f"status: {new_status}"))

    def test_basis_facts_require_visibility_of_the_record_and_its_dependencies(self):
        self._changed_record_and_dependency()
        public, asked = self._render_visible(lambda uids: uids)
        self.assertIn(DEP, asked, "dependency visibility must be queried")
        self.assertIn("status: active -&gt; blocked", public)
        self.assertIn(f"dep.{DEP}: active/active -&gt; closed/active", public)
        for hidden in ({"abcd0001"}, {DEP}):
            with self.subTest(hidden=hidden):
                body, _ = self._render_visible(lambda uids: uids - hidden)
                self.assertIn("quartz next step", body, "the visible list's own intent survives")
                self.assertNotIn("status: active -&gt; blocked", body)
                self.assertNotIn(f"dep.{DEP}:", body)
                self.assertIn("basis withheld", body)

    def test_basis_visibility_covers_the_governing_parent(self):
        parent = "face0001"
        (self.root / "vault" / "files" / f"{parent}.md").write_text(
            _front(parent, type="project", status="active", state="active"))
        (self.root / "vault" / "files" / "abcd0001.md").write_text(_front(
            "abcd0001", type="task", title="Scoped quartz work", status="active",
            state="active", owner="sage", member_of=[parent]))
        public, asked = self._render_visible(lambda uids: uids)
        self.assertIn(parent, asked)
        self.assertNotIn("basis withheld", public)
        hidden, _ = self._render_visible(lambda uids: uids - {parent})
        self.assertIn("Scoped quartz work", hidden, "the visible record still renders")
        self.assertIn("basis withheld", hidden)

    def test_dependency_visibility_is_required_even_when_its_judgments_are_excluded(self):
        from unittest.mock import patch
        self._changed_record_and_dependency()
        with patch.object(list_rows, "inbox_project_uid", return_value=DEP):
            public, asked = self._render_visible(lambda uids: uids)
            self.assertIn(DEP, asked)
            self.assertIn(f"dep.{DEP}:", public)
            hidden, _ = self._render_visible(lambda uids: uids - {DEP})
            self.assertNotIn(f"dep.{DEP}:", hidden)
            self.assertIn("basis withheld", hidden)

    def test_hidden_record_provenance_is_withheld_without_hiding_public_rows(self):
        from unittest.mock import patch
        original = list_rows.provenance
        def recorded(row, changes):
            if row.get("item_record") == "abcd0001":
                return {"state": "recorded", "author": "private-author-marker",
                        "time": "2026-09-27T00:00:00Z", "event": "private-event-marker"}
            return original(row, changes)
        with patch.object(list_rows, "provenance", side_effect=recorded):
            public, _ = self._render_visible(lambda uids: uids)
            self.assertIn("private-author-marker", public)
            self.assertIn("private-event-marker", public)
            hidden, _ = self._render_visible(lambda uids: uids - {"abcd0001"})
            self.assertIn("quartz next step", hidden)
            self.assertNotIn("private-author-marker", hidden)
            self.assertNotIn("private-event-marker", hidden)

    def test_hidden_unreadable_lists_do_not_disclose_uid_or_read_failure(self):
        public, _ = self._render_visible(lambda uids: uids)
        self.assertIn("abcd0f03", public)
        self.assertIn("UNAVAILABLE", public)
        hidden, _ = self._render_visible(lambda uids: set())
        self.assertNotIn("abcd0f03", hidden)
        self.assertNotIn("UNAVAILABLE", hidden)
        self.assertNotIn("it exists and could not be read", hidden)

    def test_a_record_the_viewer_cannot_see_never_reaches_the_page(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("_page_under_test", TOOLS / "tropo-render-roadmap.py")
        page_tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(page_tool)

        class HidesTheRecord(page_tool.ViewerContext):
            def __init__(self):
                self.as_agent, self.why_unresolved = "sage", None
            def visible(self, uids):
                return set(uids) - {"abcd0001"}          # the list is visible, its record is not
        body = page_tool.render_whats_next(page_tool.WORK_VIEW_DEFINITION["sections"][0], self.root,
                                           self.root / "boards" / "local", HidesTheRecord())
        self.assertIn("not visible to this viewer", body)
        self.assertNotIn("Scoped quartz work", body)
        self.assertIn("quartz next step", body)


if __name__ == "__main__":
    unittest.main()
