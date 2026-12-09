"""A project's decision list: the acceptance suite for dev-spec f0152774be54, lane B step 2 and
the `record` and `show` halves of step 3.

Classes named by the spec's own verify commands (never renamed):

  ProjectNamesItsDecisionList   AC3   `new` creates the list, names it in `decision_list`, and the
                                      list is found by that name in a project with forty members
  RecordAndShow                 AC4   `record` writes one accepted row; `show --json` carries seven keys
  DeclineAndTheOpenView         AC8   superseded and declined leave the open view of a decisions list
                                      only; a working list is exactly as before; and (step 4, at the end of
                                      the module) decline sets declined with its reason, the accepted row
                                      unchanged
  AcceptIsOneGesture            AC7   (step 4, at the end of the module) accept, one verb, one write
  EndToEndInAScratchStudio      AC13  (at the end of the module) one run, new project to superseded decision
  ProjectsThatPredateTheList    AC18  (show and record half) a project that names no list says so and
                                      files nothing; `record` creates, joins and names it on first use
  DecisionDates                 AC22  (record and show half) item_accepted_at once from the UTC clock,
                                      kept by a later edit; show exposes the in-force period
  ConcurrentWritesKeepEveryRow  AC1   step 1, the lock and the atomic write (built under task f01526afb440;
  InterruptedWriteLeavesTheOldFile AC2  these six reuse that suite's tests by subclassing and add what each
  LockIsNotHeldAcrossTheEmit    AC14  criterion's evidence asks beyond them: see the section at the end)
  ContentionFailsLoudly         AC15
  EventFollowsTheRename         AC16
  StaleTempFileIsHarmless       AC17

Classes added by this build, each a rule the brief binds:

  NewListJoinsAProject                    `tropo-list.py new --member-of`
  ListShowPrintsTheDecisionFields         `tropo-list.py show` prints three fields; `--json` carries seven
  RowsResolveThroughTheNamedProjectOnly   Mike's authority boundary: two projects whose lists share row ids
  RecordTakesTheListLockForTheWriteOnly   step 1's lock discipline, on the decisions write

Every case runs the real tools in a scratch Studio built from them (the project fixture of
test_project_inbox_on_activation, with this tree's tools and capsules copied in and committed, so
the Studio's own tropo-list.py and tropo-project.py act on it). Rows in fixtures use the native
row fields only (item_owner, item_status, item_relates_to, item_evidence, item_why).

A test that needs code this build adds fails BY ASSERTION when the code is absent (a red by
import error proves nothing): see `_module`.

Run from vault/tools/tests:
    python3 -B -m unittest test_project_decision_list_f0152774be54 -v
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import importlib
import io
import json
import os
import re
import shutil
import shlex
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import yaml

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import list_rows  # noqa: E402
from tests import test_project_inbox_on_activation as inbox_tests  # noqa: E402

PROJECT = inbox_tests.PROJECT      # "spring workshop": seeded with no decision_list (predates this build)
SIBLING = inbox_tests.SIBLING      # "summer festival": seeded the same way
ACTOR = "researcher"               # the fixture's agent, resolvable by tropo-project's actor rule
ACTOR_UID = "aaaa00000044"         # its governed identity: the viewer the access check asks about
NOT_NAMED = "no decision list named"
SEVEN = ("item_id", "item_text", "item_owner", "item_status", "item_relates_to", "item_evidence", "item_why")
DECISION_STATUSES = ["proposed", "accepted", "superseded", "declined"]
STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
LOCK_DIR_REL = Path(".tropo-studio") / "lock-transactions"


def _front(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text.split("---", 2)[1]) or {}


def _sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _snapshot(folder: Path) -> dict:
    if not folder.is_dir():
        return {}
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def governed_path_missing(root: Path, uid: str) -> bool:
    """No governed record in this Studio has this uid."""
    return not sorted((Path(root) / "vault" / "files").glob(f"*{uid}*.md"))


def _members(value) -> list:
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


class DecisionStudio:
    """A scratch Studio from the real tools, holding two governed projects that predate the list."""

    def __init__(self) -> None:
        fx = inbox_tests.ProjectInboxActivation()
        fx.setUp()
        self.fx = fx
        self.root = root = fx.root
        shutil.copytree(TOOLS.parent / "capsules", root / "vault" / "capsules", dirs_exist_ok=True)
        tools = root / "vault" / "tools"
        tools.mkdir(parents=True, exist_ok=True)
        for script in TOOLS.glob("*.py"):
            shutil.copy2(script, tools / script.name)
        shutil.copytree(TOOLS / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"),
                        dirs_exist_ok=True)
        # Committed, because the index refuses uncommitted derivation inputs, and the tools carry records.
        subprocess.run(["git", "add", "vault/capsules", "vault/tools"], cwd=root, check=True)
        fx.studio.commit_sources("tools and capsules")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            fx.studio.prime()
        self.tools = tools

    def close(self) -> None:
        self.fx.doCleanups()

    # -- running the Studio's own tools ---------------------------------------------------------
    def env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
        env["TROPO_TELEMETRY_ROOT"] = str(self.root / ".tropo-studio" / "telemetry")
        return env

    def project(self, *args, actor: str | None = ACTOR) -> subprocess.CompletedProcess:
        argv = [sys.executable, "-B", str(self.tools / "tropo-project.py"), "--studio", str(self.root)]
        if actor:
            argv += ["--as", actor]
        return subprocess.run(argv + list(args), cwd=self.root, capture_output=True, text=True,
                              env=self.env(), timeout=600)

    def lst(self, *args) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(self.tools / "tropo-list.py"), *args],
                              cwd=self.root, capture_output=True, text=True, env=self.env(), timeout=600)

    # -- reading what the tools wrote ------------------------------------------------------------
    def record_path(self, uid: str) -> Path:
        hits = sorted((self.root / "vault" / "files").glob(f"*{uid}*.md"))
        assert hits, f"no record file for {uid}"
        return hits[0]

    def front(self, uid: str) -> dict:
        return _front(self.record_path(uid))

    def data_path(self, list_uid: str) -> Path:
        return self.root / "vault" / "lists" / f"{list_uid}.jsonl"

    def rows(self, list_uid: str) -> list:
        return list_rows.read_rows(self.data_path(list_uid))

    def decision_lists_of(self, project_uid: str) -> list:
        """Every list of kind decisions whose member_of names the project, read from the files."""
        found = []
        for path in sorted((self.root / "vault" / "files").glob("*.md")):
            text = path.read_text(encoding="utf-8", errors="replace")
            if "type: list" not in text:
                continue
            front = _front(path)
            if front.get("type") == "list" and front.get("list_kind") == "decisions" \
                    and project_uid in _members(front.get("member_of")):
                found.append(str(front.get("uid")))
        return found

    def drop_field(self, uid: str, field: str) -> None:
        path = self.record_path(uid)
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = [line for line in lines if not line.startswith(f"{field}:")]
        assert len(kept) == len(lines) - 1, f"{field} was not one line of {uid}'s record"
        path.write_text("".join(kept), encoding="utf-8")

    def set_field(self, uid: str, field: str, value: str) -> None:
        path = self.record_path(uid)
        text = path.read_text(encoding="utf-8")
        new, n = re.subn(rf"^{field}:.*$", f"{field}: '{value}'", text, count=1, flags=re.M)
        assert n == 1, f"{field} is not a line of {uid}'s record"
        path.write_text(new, encoding="utf-8")

    def freshen(self, uids) -> None:
        # This tree's own freshener, run against this Studio's root. Never this Studio's copy on sys.path: a
        # later test's Studio would then load a copy that was deleted with this one.
        from lib.project_inbox import _tool
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = _tool("tropo-rebuild-index").freshen_many(list(uids), self.root)
        assert code == 0, f"fixture freshen failed for {uids}"

    def index_members(self, project_uid: str) -> list:
        rows = [json.loads(line) for line in (self.root / "vault" / "00-index.jsonl").read_text().splitlines()
                if line.strip()]
        return [r["uid"] for r in rows if project_uid in _members(r.get("member_of"))]


class _Case(unittest.TestCase):
    """One fresh scratch Studio per test, closed afterwards."""

    def setUp(self) -> None:
        self.s = DecisionStudio()
        self.addCleanup(self.s.close)
        self.root = self.s.root

    # -- the code this build adds, imported so its absence is a red by assertion ----------------
    def _module(self, name: str):
        try:
            return importlib.import_module(name)
        except ImportError as exc:
            self.fail(f"{name} is not importable ({exc}); this build has not added it")

    def pd(self):
        return self._module("lib.project_decisions")

    def needs(self, module, *names) -> None:
        for name in names:
            self.assertTrue(hasattr(module, name), f"{module.__name__} has no {name}")

    # -- gestures ----------------------------------------------------------------------------------
    def ok(self, proc: subprocess.CompletedProcess) -> subprocess.CompletedProcess:
        self.assertEqual(proc.returncode, 0, f"exit {proc.returncode}\n{proc.stdout}\n{proc.stderr}")
        return proc

    def new_project(self, title: str) -> dict:
        return json.loads(self.ok(self.s.project("new", title)).stdout)

    def named(self, project_uid: str):
        return self.s.front(project_uid).get("decision_list")

    def record(self, project_uid: str, text: str, owner: str = "alice", why: str | None = None,
               ok: bool = True) -> subprocess.CompletedProcess:
        args = ["decisions", project_uid, "record", "--text", text, "--owner", owner]
        if why is not None:
            args += ["--why", why]
        proc = self.s.project(*args)
        return self.ok(proc) if ok else proc

    def show_json(self, project_uid: str) -> dict:
        proc = self.ok(self.s.project("decisions", project_uid, "show", "--json"))
        try:
            return json.loads(proc.stdout)
        except ValueError:
            self.fail(f"decisions show --json printed no JSON:\n{proc.stdout}")

    def project_with_list(self, title: str) -> tuple:
        result = self.new_project(title)
        project = result["project"]
        listed = self.named(project)
        self.assertTrue(listed, f"new did not name a decision list on {project}")
        return project, str(listed)

    def new_list(self, title: str, *extra) -> str:
        proc = self.ok(self.s.lst("new", "--title", title, "--as", ACTOR, *extra))
        return proc.stdout.splitlines()[0].split()[2]

    def seed_source(self, uid: str, project: str, scope: str | None = None, title: str = "Caterer's note") -> Path:
        """A governed source record a row can cite, filed in the project."""
        path = self.root / "vault" / "files" / f"{uid}.md"
        path.write_text(
            f"---\nuid: '{uid}'\ntype: document\ntitle: \"{title}\"\nowner: {ACTOR}\nstatus: active\nstate: active\n"
            + (f"extraction_scope: {scope}\n" if scope else "")
            + f"member_of:\n  - '{project}'\nschema_version: 2\n---\n\nLine one.\nLine two.\nLine three.\nLine four.\n",
            encoding="utf-8")
        self.s.freshen([uid])
        return path

    def plant(self, list_uid: str, rows: list) -> None:
        """Fixture rows written straight into a data file: native fields only."""
        for row in rows:
            list_rows.validate_row(row, caller_supplied=False)
        list_rows.write_rows(self.s.data_path(list_uid), rows)


def _four_rows() -> list:
    return [
        {"item_id": "r1", "item_text": "Venue is the north hall", "item_owner": "alice", "item_status": "accepted"},
        {"item_id": "r2", "item_text": "Venue was the old barn", "item_owner": "alice", "item_status": "superseded"},
        {"item_id": "r3", "item_text": "Move the venue to the car park", "item_owner": "alice", "item_status": "declined"},
        {"item_id": "r4", "item_text": "Cap attendance at 80", "item_owner": "bob", "item_status": "proposed",
         "item_relates_to": "r5"},
    ]


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC3
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class ProjectNamesItsDecisionList(_Case):
    """AC3: creating a project creates its decision list as a member of that project and names it in
    the project record (`decision_list`), and the list is found through that name in a project with
    forty members. Control: with the field removed, the lookup reports the list as not named."""

    def test_new_creates_the_decision_list_as_a_member_and_names_it(self):
        result = self.new_project("Empty Workshop")
        project = result["project"]
        listed = self.named(project)
        self.assertTrue(listed, "the new project record names no decision_list")
        self.assertEqual(result.get("decision_list"), listed, "new's receipt does not name the list it created")
        wrapper = self.s.front(str(listed))
        self.assertEqual(wrapper.get("type"), "list")
        self.assertEqual(wrapper.get("list_kind"), "decisions")
        self.assertEqual(_members(wrapper.get("member_of")), [project],
                         "the decision list is not a member of exactly its project")
        self.assertEqual(list_rows.as_list(wrapper.get("list_statuses")), DECISION_STATUSES)
        self.assertTrue(self.s.data_path(str(listed)).is_file(), "the list's data file was not created")
        self.assertEqual(self.s.rows(str(listed)), [])
        self.assertEqual(self.s.decision_lists_of(project), [str(listed)])

    def _forty(self) -> tuple:
        """A project with exactly forty members: its decision list, its inbox, three decoy
        decisions lists whose uids sort first, and notes."""
        project, listed = self.project_with_list("Crowded Workshop")
        decoys = [f"aaaa0000000{i}" for i in range(3)]
        for uid in decoys:
            self.assertLess(uid, listed, "a decoy must sort before the real list")
            (self.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: '{uid}'\ntype: list\ntitle: Decoy decisions {uid}\nowner: {ACTOR}\nstate: active\n"
                f"data_path: vault/lists/{uid}.jsonl\nlist_kind: decisions\n"
                f"member_of:\n  - '{project}'\nextraction_scope: private\n---\n\nDecoy.\n", encoding="utf-8")
            self.plant(uid, [{"item_id": "r1", "item_text": f"Decoy decision {uid}", "item_owner": "mallory",
                              "item_status": "accepted"}])
        before = self.s.index_members(project)
        notes = []
        for n in range(40 - len(before) - len(decoys)):
            uid = f"aaaa0000f{n:03d}"
            (self.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: '{uid}'\ntype: note\ntitle: Member note {n}\nowner: {ACTOR}\nstatus: active\n"
                f"state: active\nmember_of:\n  - '{project}'\nextraction_scope: private\n---\n\nNote.\n",
                encoding="utf-8")
            notes.append(uid)
        self.s.freshen(decoys + notes)
        self.assertEqual(len(self.s.index_members(project)), 40, "the fixture project does not have forty members")
        return project, listed, decoys

    def test_the_list_is_found_by_its_name_in_a_project_with_forty_members(self):
        project, listed, decoys = self._forty()
        pd = self.pd()
        self.needs(pd, "named_list")
        self.assertEqual(pd.named_list(self.root, project), listed)
        shown = self.show_json(project)
        self.assertEqual(shown.get("decision_list"), listed)
        self.record(project, "Doors open at nine")
        self.assertEqual([r.get("item_text") for r in self.s.rows(listed)], ["Doors open at nine"])
        for uid in decoys:
            self.assertEqual([r["item_text"] for r in self.s.rows(uid)], [f"Decoy decision {uid}"])

    def test_CONTROL_without_the_field_the_lookup_reports_not_named_and_never_guesses(self):
        project, listed, decoys = self._forty()
        pd = self.pd()
        self.needs(pd, "named_list")
        self.s.drop_field(project, "decision_list")
        self.assertIsNone(pd.named_list(self.root, project),
                          "a project with no decision_list field was given a list from its members")
        files, lists = _snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists")
        proc = self.ok(self.s.project("decisions", project, "show"))
        self.assertIn(NOT_NAMED, proc.stdout)
        self.assertIsNone(self.show_json(project).get("decision_list"))
        self.assertEqual(_snapshot(self.root / "vault" / "files"), files)
        self.assertEqual(_snapshot(self.root / "vault" / "lists"), lists)

    def test_a_project_that_names_another_projects_list_is_refused(self):
        project, _mine = self.project_with_list("Spring Fair")
        _other, theirs = self.project_with_list("Autumn Fair")
        self.s.set_field(project, "decision_list", theirs)
        before = _sha(self.s.data_path(theirs))
        proc = self.s.project("decisions", project, "show")
        self.assertNotEqual(proc.returncode, 0, "a list outside the project was read as its decision list")
        self.assertIn(theirs, proc.stderr)
        # Refused because the list is not this project's, not only because another project holds it (F5's rule).
        self.assertIn(f"{theirs} is not a member of {project}", proc.stderr)
        proc = self.record(project, "Written into another project", ok=False)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(_sha(self.s.data_path(theirs)), before)

    def test_a_project_that_names_a_list_that_does_not_exist_says_so_to_a_permitted_caller(self):
        """Independent read F2: the caller may read the project, so a dangling field is said as that, never as an
        access refusal."""
        project, _mine = self.project_with_list("Dangling Fair")
        self.s.set_field(project, "decision_list", "aaaa0000dead")
        self.s.freshen([project])
        for args in (("show",), ("show", "--json"), ("record", "--text", "Doors at nine", "--owner", "alice")):
            with self.subTest(args=args[0] + (" --json" if "--json" in args else "")):
                proc = self.s.project("decisions", project, *args)
                self.assertNotEqual(proc.returncode, 0, proc.stdout)
                self.assertIn("no record aaaa0000dead exists", proc.stderr)
                self.assertNotIn("unavailable to this caller", proc.stderr)

    def test_a_list_that_is_a_member_of_two_projects_is_no_projects_list(self):
        """Independent read F5: a decision binds only its own project, so a list that two projects share is
        refused to both, and a record in one never becomes a decision of the other."""
        project, mine = self.project_with_list("Shared Fair")
        self.record(project, "Venue is the north hall")
        sibling, _theirs = self.project_with_list("Sibling Fair")
        path = self.s.record_path(mine)
        text = path.read_text(encoding="utf-8")
        text, n = re.subn(r"^member_of:\n(  - [^\n]*\n)+", f"member_of:\n  - '{project}'\n  - '{sibling}'\n", text,
                          count=1, flags=re.M)
        if not n:
            text, n = re.subn(r"^member_of:.*$", f"member_of: ['{project}', '{sibling}']", text, count=1, flags=re.M)
        self.assertEqual(n, 1, "the list's member_of could not be edited")
        path.write_text(text, encoding="utf-8")
        self.s.set_field(sibling, "decision_list", mine)
        self.s.freshen([mine, sibling])
        before = _sha(self.s.data_path(mine))
        proc = self.record(sibling, "Sibling-only: fireworks at ten", owner="bob", ok=False)
        self.assertNotEqual(proc.returncode, 0, "a record in one project was written into a list another project holds")
        self.assertIn("member of another project as well", proc.stderr)
        self.assertEqual(_sha(self.s.data_path(mine)), before)
        proc = self.s.project("decisions", project, "show")
        self.assertNotEqual(proc.returncode, 0, "a list two projects share was read as one project's decisions")
        self.assertIn("member of another project as well", proc.stderr)

    def test_CONTROL_a_project_that_names_its_own_list_is_read(self):
        project, mine = self.project_with_list("Winter Fair")
        self.record(project, "Mulled wine at the gate")
        shown = self.show_json(project)
        self.assertEqual(shown.get("decision_list"), mine)
        self.assertEqual([r["item_text"] for r in shown.get("rows", [])], ["Mulled wine at the gate"])


class NewListJoinsAProject(_Case):
    """`tropo-list.py new --member-of <project>`: the list joins that project instead of the Studio
    inbox. Without the flag nothing changes."""

    def test_member_of_joins_the_named_project(self):
        uid = self.new_list("Venue shortlist", "--member-of", PROJECT)
        self.assertEqual(_members(self.s.front(uid).get("member_of")), [PROJECT])

    def test_CONTROL_without_the_flag_the_list_joins_what_it_joined_before(self):
        uid = self.new_list("Loose notes")
        members = _members(self.s.front(uid).get("member_of"))
        self.assertNotIn(PROJECT, members)
        self.assertEqual(len(members), 1)

    def test_member_of_a_uid_that_is_not_a_live_project_is_refused_and_writes_nothing(self):
        files = _snapshot(self.root / "vault" / "files")
        proc = self.s.lst("new", "--title", "Nowhere", "--as", ACTOR, "--member-of", "deadbeef0000")
        self.assertNotEqual(proc.returncode, 0)
        # The refusal is the liveness rule's, naming the uid: an unknown flag would also exit non-zero.
        self.assertIn("deadbeef0000 is not a live project", proc.stdout + proc.stderr)
        self.assertEqual(_snapshot(self.root / "vault" / "files"), files)

    def test_member_of_a_live_record_that_is_not_a_project_is_refused_and_writes_nothing(self):
        other = self.new_list("Not a project")
        files = _snapshot(self.root / "vault" / "files")
        proc = self.s.lst("new", "--title", "Inside a list", "--as", ACTOR, "--member-of", other)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(f"{other} is not a live project", proc.stdout + proc.stderr)
        self.assertEqual(_snapshot(self.root / "vault" / "files"), files)

    def test_kind_decisions_is_born_with_its_four_statuses(self):
        uid = self.new_list("Fair decisions", "--kind", "decisions", "--member-of", PROJECT)
        front = self.s.front(uid)
        self.assertEqual(front.get("list_kind"), "decisions")
        self.assertEqual(list_rows.as_list(front.get("list_statuses")), DECISION_STATUSES)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC4
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class _RecordAndShowCases:
    """AC4: recording a decision writes one accepted row with the decision text, an owner and a
    reason, and show as JSON prints the seven keys for every row. Run as RecordAndShow (below), with the
    access, editability and disclosure cases AC4's evidence names."""

    def test_record_writes_one_accepted_row_with_text_owner_and_why(self):
        project, listed = self.project_with_list("Spring Show")
        proc = self.record(project, "The venue is the north hall", owner="alice", why="It seats 120")
        rows = self.s.rows(listed)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.get("item_status"), "accepted")
        self.assertEqual(row.get("item_text"), "The venue is the north hall")
        self.assertEqual(row.get("item_owner"), "alice")
        self.assertEqual(row.get("item_why"), "It seats 120")
        self.assertEqual(row.get("item_added_by"), ACTOR)
        self.assertNotIn("owner", row, "a custom owner field was written beside item_owner")
        receipt = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(receipt.get("row"), row["item_id"])
        self.assertEqual(receipt.get("decision_list"), listed)

    def test_the_actor_may_follow_the_verb_as_the_spec_writes_it(self):
        project, listed = self.project_with_list("Summer Show")
        self.ok(self.s.project("decisions", project, "record", "--text", "Tickets cost ten", "--owner", "bob",
                               "--as", ACTOR, actor=None))
        self.assertEqual([r.get("item_added_by") for r in self.s.rows(listed)], [ACTOR])

    def test_show_json_carries_the_seven_keys_for_every_row(self):
        project, listed = self.project_with_list("Garden Show")
        self.record(project, "Lunch is sandwiches", owner="carol", why="No kitchen")
        self.record(project, "Parking is free", owner="dan")
        self.seed_source("aaaa0000e001", project)   # a real source this caller may see (AC4's disclosure rule)
        evidence = {"source": "aaaa0000e001", "first_line": 3, "last_line": 4,
                    "lines_sha256": "0" * 64, "source_sha256": "1" * 64}
        rows = self.s.rows(listed) + [{"item_id": "r9", "item_text": "Lunch is a hog roast", "item_owner": "carol",
                                       "item_status": "proposed", "item_relates_to": "r1",
                                       "item_evidence": evidence, "item_why": "The caterer offered"}]
        self.plant(listed, rows)
        shown = self.show_json(project)
        self.assertEqual(len(shown.get("rows", [])), 3)
        for row in shown["rows"]:
            self.assertEqual([k for k in SEVEN if k not in row], [], f"row {row.get('item_id')} lacks keys")
        by_id = {r["item_id"]: r for r in shown["rows"]}
        self.assertEqual(by_id["r9"]["item_relates_to"], "r1")
        self.assertEqual(by_id["r9"]["item_evidence"], evidence)
        self.assertEqual(by_id["r9"]["item_why"], "The caterer offered")
        self.assertEqual(by_id["r1"]["item_why"], "No kitchen")
        self.assertIsNone(by_id["r2"]["item_why"])

    def test_show_text_prints_every_row_with_owner_status_and_why(self):
        project, _listed = self.project_with_list("Craft Show")
        self.record(project, "Stalls are free", owner="erin", why="To fill the hall")
        out = self.ok(self.s.project("decisions", project, "show")).stdout
        self.assertIn("Stalls are free", out)
        self.assertIn("erin", out)
        self.assertIn("accepted", out)
        self.assertIn("To fill the hall", out)

    def test_a_multi_line_text_cannot_print_a_line_that_looks_like_a_row(self):
        project, _listed = self.project_with_list("Forgery Show")
        forged = "Line one\n  r9  [accepted]  forged row"
        self.record(project, forged, owner="alice\n  r8  [accepted]  forged owner",
                    why="why\n  r7  [accepted]  forged why")
        out = self.ok(self.s.project("decisions", project, "show")).stdout
        rows = re.findall(r"^  (r\d+)\s+\[", out, flags=re.M)
        self.assertEqual(rows, ["r1"], f"text show prints lines that look like rows:\n{out}")
        self.assertIn("forged row", out, "the continuation line was dropped, not indented")

    def test_CONTROL_json_keeps_the_multi_line_text_as_stored(self):
        project, _listed = self.project_with_list("Stored Show")
        forged = "Line one\n  r9  [accepted]  forged row"
        self.record(project, forged, owner="alice")
        self.assertEqual([r["item_text"] for r in self.show_json(project)["rows"]], [forged])

    def test_empty_text_is_refused_and_nothing_is_written(self):
        project, listed = self.project_with_list("Book Show")
        before = _sha(self.s.data_path(listed))
        for text in ("", "   "):
            proc = self.record(project, text, owner="alice", ok=False)
            self.assertNotEqual(proc.returncode, 0, f"text {text!r} was recorded")
            self.assertIn("--text", proc.stderr)
        self.assertEqual(_sha(self.s.data_path(listed)), before)

    def test_empty_owner_is_refused_and_nothing_is_written(self):
        project, listed = self.project_with_list("Film Show")
        before = _sha(self.s.data_path(listed))
        for owner in ("", "  "):
            proc = self.record(project, "Screen at eight", owner=owner, ok=False)
            self.assertNotEqual(proc.returncode, 0, f"owner {owner!r} was recorded")
            self.assertIn("--owner", proc.stderr)
        self.assertEqual(_sha(self.s.data_path(listed)), before)


class ListShowPrintsTheDecisionFields(_Case):
    """`tropo-list.py show` prints item_relates_to, item_evidence and item_why; `show --json` carries
    the seven keys for every row (a row without one carries it as null)."""

    ROWS = [
        {"item_id": "r1", "item_text": "Venue is the north hall", "item_owner": "alice", "item_status": "accepted",
         "item_why": "It seats 120"},
        {"item_id": "r2", "item_text": "Venue is the south hall", "item_owner": "alice", "item_status": "proposed",
         "item_relates_to": "r1", "item_why": "The north hall floods",
         "item_evidence": {"source": "aaaa0000e002", "first_line": 7, "last_line": 9,
                           "lines_sha256": "2" * 64, "source_sha256": "3" * 64}},
    ]

    def test_show_prints_relates_to_evidence_and_why(self):
        uid = self.new_list("Plain decisions")
        self.plant(uid, self.ROWS)
        out = self.ok(self.s.lst("show", uid)).stdout
        self.assertIn("item_relates_to: r1", out)
        self.assertIn("item_why: The north hall floods", out)
        self.assertIn("item_why: It seats 120", out)
        self.assertRegex(out, r"item_evidence: .*aaaa0000e002")
        self.assertRegex(out, r"item_evidence: .*\"first_line\": 7")

    def test_show_json_carries_the_seven_keys_for_every_row(self):
        uid = self.new_list("Plain decisions")
        self.plant(uid, self.ROWS)
        proc = self.ok(self.s.lst("show", uid, "--json"))
        try:
            shown = json.loads(proc.stdout)
        except ValueError:
            self.fail(f"show --json printed no JSON:\n{proc.stdout}")
        self.assertEqual([r.get("item_id") for r in shown.get("rows", [])], ["r1", "r2"])
        for row in shown["rows"]:
            self.assertEqual([k for k in SEVEN if k not in row], [], f"row {row.get('item_id')} lacks keys")
        self.assertIsNone(shown["rows"][0]["item_relates_to"])
        self.assertEqual(shown["rows"][1]["item_evidence"], self.ROWS[1]["item_evidence"])


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC8, the view half
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class DeclineAndTheOpenView(_Case):
    """AC8 (view half): neither a declined nor a superseded row appears in the open view of a list
    whose kind is decisions; a working list that uses those words as statuses behaves exactly as
    before, and the shared finished set is unchanged. Declining itself is step 4, not built here."""

    def _open_ids(self, uid: str) -> list:
        out = self.ok(self.s.lst("show", uid, "--open", "--as", ACTOR)).stdout
        return re.findall(r"^  (r\d+)\b", out, flags=re.M)

    def test_superseded_and_declined_leave_the_open_view_of_a_decisions_list(self):
        # A decisions list is read through the one gate, so it is a project's, read by a caller who may see both.
        uid = self.new_list("Fair decisions", "--kind", "decisions", "--member-of", PROJECT)
        self.plant(uid, _four_rows())
        self.assertEqual(self._open_ids(uid), ["r1", "r4"])
        everything = self.ok(self.s.lst("show", uid, "--as", ACTOR)).stdout
        self.assertEqual(re.findall(r"^  (r\d+)\b", everything, flags=re.M), ["r1", "r2", "r3", "r4"],
                         "show without --open must still print every row")

    def test_CONTROL_a_working_list_with_the_same_rows_shows_them_all(self):
        uid = self.new_list("Researcher to-do", "--kind", "working")
        self.plant(uid, _four_rows())
        self.assertEqual(self._open_ids(uid), ["r1", "r2", "r3", "r4"])
        position = list_rows.open_position(self.root, ACTOR)
        self.assertEqual(position["outcome"], "found")
        self.assertEqual(sorted(r["item_id"] for r in position["rows"]), ["r1", "r2", "r3", "r4"])

    def test_CONTROL_an_ordinary_list_with_the_same_rows_shows_them_all(self):
        uid = self.new_list("Plain list")
        self.plant(uid, _four_rows())
        self.assertEqual(self._open_ids(uid), ["r1", "r2", "r3", "r4"])

    def test_the_shared_finished_set_is_unchanged_and_the_kind_decides(self):
        self.assertEqual(list_rows.FINISHED_STATUSES, frozenset({"done", "dropped"}))
        self.needs(list_rows, "finished_statuses")
        self.assertEqual(list_rows.finished_statuses({"list_kind": "working"}), list_rows.FINISHED_STATUSES)
        self.assertEqual(list_rows.finished_statuses({}), list_rows.FINISHED_STATUSES)
        self.assertEqual(list_rows.finished_statuses({"list_kind": "decisions"}),
                         frozenset({"done", "dropped", "superseded", "declined"}))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC18, the show and record half
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class ProjectsThatPredateTheList(_Case):
    """AC18 (show and record half): in a project created before this change, which names no decision
    list, show says no decision list is named and files nothing, and record creates the list, joins
    it to the project and names it in the project record on first use. The spec's control (propose
    refuses with the same sentence) belongs to step 3 and is not built here."""

    def test_show_says_no_decision_list_is_named_and_files_nothing(self):
        self.assertIsNone(self.named(PROJECT), "the fixture project already names a list")
        before = (_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists"),
                  _snapshot(self.root / "projects"))
        proc = self.ok(self.s.project("decisions", PROJECT, "show"))
        self.assertIn(NOT_NAMED, proc.stdout)
        shown = self.show_json(PROJECT)
        self.assertIsNone(shown.get("decision_list"))
        self.assertEqual(shown.get("outcome"), NOT_NAMED)
        self.assertEqual(shown.get("rows"), [])
        after = (_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists"),
                 _snapshot(self.root / "projects"))
        self.assertEqual(after, before, "show filed something")
        self.assertEqual(self.s.decision_lists_of(PROJECT), [])

    def test_record_creates_joins_and_names_the_list_on_first_use(self):
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        listed = self.named(PROJECT)
        self.assertTrue(listed, "record did not name a decision list in the project record")
        wrapper = self.s.front(str(listed))
        self.assertEqual(wrapper.get("list_kind"), "decisions")
        self.assertEqual(_members(wrapper.get("member_of")), [PROJECT])
        self.assertEqual([r["item_text"] for r in self.s.rows(str(listed))], ["The workshop starts at ten"])
        self.record(PROJECT, "Lunch is at one", owner="bob")
        self.assertEqual(self.named(PROJECT), listed, "a second record renamed the list")
        self.assertEqual(self.s.decision_lists_of(PROJECT), [str(listed)], "a second list was created")
        self.assertEqual(len(self.s.rows(str(listed))), 2)
        self.assertIsNone(self.named(SIBLING), "recording in one project named a list in another")

    def test_two_first_records_at_once_make_one_list_holding_both_rows(self):
        """A second first-record starts while this one is creating the list: it must find the list this one
        names, not make its own. Deterministic: the second writer is started from inside this writer's list
        creation, and is given up to 20 seconds to finish before this one goes on."""
        pd = self.pd()
        self.needs(pd, "record", "prepare_with_new_list")
        real = pd.prepare_with_new_list
        other = []

        def racing(*args, **kwargs):
            if not other:
                argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root),
                        "--as", ACTOR, "decisions", PROJECT, "record", "--text", "Lunch is at one", "--owner", "bob"]
                other.append(subprocess.Popen(argv, cwd=self.root, env=self.s.env(),
                                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True))
                try:
                    other[0].wait(timeout=20)
                except subprocess.TimeoutExpired:
                    pass   # it is waiting for this writer, as it should
            return real(*args, **kwargs)

        refused = None
        with mock.patch.object(pd, "prepare_with_new_list", racing), contextlib.redirect_stderr(io.StringIO()):
            try:
                pd.record(self.root, PROJECT, text="The workshop starts at ten", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
            except pd.DecisionListError as exc:   # a lost race shows as a refusal or a second list: both are red
                refused = str(exc)
        out, err = other[0].communicate(timeout=300)
        self.assertIsNone(refused, f"this writer was refused: {refused}")
        self.assertEqual(other[0].returncode, 0, out + err)
        self.assertEqual(len(self.s.decision_lists_of(PROJECT)), 1, "two first records made two lists")
        listed = str(self.named(PROJECT))
        self.assertEqual(sorted(r["item_text"] for r in self.s.rows(listed)),
                         ["Lunch is at one", "The workshop starts at ten"])

    def test_four_first_records_at_once_make_one_list_holding_every_row(self):
        """Four real processes, started together, on a project that names no list."""
        argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root), "--as", ACTOR,
                "decisions", PROJECT, "record", "--owner", "alice", "--text"]
        procs = [subprocess.Popen(argv + [f"Decision {n}"], cwd=self.root, env=self.s.env(), stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) for n in range(4)]
        outcomes = [(p.communicate(timeout=600), p.returncode) for p in procs]
        for (out, err), code in outcomes:
            self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.s.decision_lists_of(PROJECT)), 1, "concurrent first records made several lists")
        listed = str(self.named(PROJECT))
        self.assertEqual(sorted(r["item_text"] for r in self.s.rows(listed)), [f"Decision {n}" for n in range(4)])
        created = [json.loads(out.strip().splitlines()[-1]).get("created_list") for (out, _err), _code in outcomes]
        self.assertEqual(created.count(True), 1, f"created_list per writer: {created}")

    def test_an_empty_decision_list_field_is_filled_not_doubled(self):
        path = self.s.record_path(PROJECT)
        text = path.read_text(encoding="utf-8")
        end = text.index("\n---", 3)
        path.write_text(text[:end] + "\ndecision_list: ''" + text[end:], encoding="utf-8")
        self.assertIn(NOT_NAMED, self.ok(self.s.project("decisions", PROJECT, "show")).stdout)
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("decision_list:")]
        self.assertEqual(len(lines), 1, f"the project record carries {lines}")
        listed = self.named(PROJECT)
        self.assertTrue(listed)
        self.assertEqual([r["item_text"] for r in self.s.rows(str(listed))], ["The workshop starts at ten"])

    def test_CONTROL_a_record_without_the_key_gains_exactly_one(self):
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        path = self.s.record_path(PROJECT)
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("decision_list:")]
        self.assertEqual(lines, [f"decision_list: '{self.named(PROJECT)}'"])

    def test_a_row_that_cannot_be_written_after_creation_says_the_list_was_created(self):
        """Independent read F3, as Talos T127 ruled: a first record creates the list empty and then writes the row
        under the list's lock. When that write cannot happen (here, another process holds every list lock), the
        refusal says exactly what is true: the list was created and named, no decision was recorded, run the same
        command again. It never says "Nothing was written". The same command then records the decision."""
        pd = self.pd()
        from lib import lock_transaction
        real = lock_transaction.exclusive_workspace_lock

        def held(*args, **kwargs):
            if Path(str(kwargs.get("path", ""))).name.startswith("list-"):
                raise lock_transaction.LockContention("held by another process (test)")
            return real(*args, **kwargs)

        with mock.patch.object(lock_transaction, "exclusive_workspace_lock", side_effect=held), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(pd.DecisionListError) as caught:
            pd.record(self.root, PROJECT, text="The workshop starts at ten", owner="alice", actor=ACTOR,
                      viewer=ACTOR_UID)
        said = str(caught.exception)
        listed = self.named(PROJECT)
        self.assertTrue(listed, f"the refusal came before the list was created: {said}")
        self.assertEqual(self.s.decision_lists_of(PROJECT), [str(listed)])
        self.assertEqual(self.s.rows(str(listed)), [], "a refused record wrote a row")
        self.assertNotIn("Nothing was written", said, "the refusal denies the list it created")
        for words in (f"decision list {listed} was created and named", "no decision was recorded",
                      "Run the same command again"):
            self.assertIn(words, said)
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        self.assertEqual([r["item_text"] for r in self.s.rows(str(listed))], ["The workshop starts at ten"])

    def test_a_record_that_lands_while_the_empty_list_file_is_being_made_is_not_lost(self):
        """Argus A226's gate on 0149939d38: the list is named before its empty file exists, so a second record can
        write its row at that moment. The first then replaced the file with an empty one: both said accepted and one
        decision was gone. The second writer here is a real CLI process, run at the instant the first makes the file,
        by whichever way it makes it."""
        pd = self.pd()
        from lib import list_rows
        real_write = list_rows.write_rows
        second = []

        def run_second():
            if not second:
                argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root),
                        "--as", ACTOR, "decisions", PROJECT, "record", "--text", "Lunch is at one", "--owner", "bob"]
                second.append(subprocess.run(argv, cwd=self.root, env=self.s.env(), capture_output=True, text=True,
                                             timeout=600))

        def writing(path, rows):
            rows = list(rows)
            if not rows:
                run_second()
            return real_write(path, rows)

        def opening(path, mode="r", *args, **kwargs):
            if "x" in mode:
                run_second()
            return open(path, mode, *args, **kwargs)

        with mock.patch.object(list_rows, "write_rows", writing), \
                mock.patch.object(pd, "open", opening, create=True), contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, PROJECT, text="The workshop starts at ten", owner="alice", actor=ACTOR,
                      viewer=ACTOR_UID)
        self.assertTrue(second, "the second record never ran: the file was made some way this test does not see")
        self.assertEqual(second[0].returncode, 0, second[0].stdout + second[0].stderr)
        self.assertEqual(len(self.s.decision_lists_of(PROJECT)), 1)
        rows = self.s.rows(str(self.named(PROJECT)))
        self.assertEqual(sorted(r["item_text"] for r in rows), ["Lunch is at one", "The workshop starts at ten"])
        self.assertEqual(len({r["item_id"] for r in rows}), 2, f"two rows share an id: {rows}")

    def test_a_full_disk_after_creation_says_the_list_was_created(self):
        """Argus A226's gate: a filesystem error after the list was named went past the handler. Both writes that can
        fail are tried: the empty file, and the first row."""
        import errno
        pd = self.pd()
        from lib import list_rows
        real_write = list_rows.write_rows
        full = OSError(errno.ENOSPC, "No space left on device")

        def no_room_for_rows(path, rows):
            rows = list(rows)
            if rows:
                raise full
            return real_write(path, rows)

        def no_room_for_a_file(path, mode="r", *args, **kwargs):
            if "x" in mode:
                raise full
            return open(path, mode, *args, **kwargs)

        for project, fault in ((PROJECT, mock.patch.object(list_rows, "write_rows", no_room_for_rows)),
                               (SIBLING, mock.patch.object(pd, "open", no_room_for_a_file, create=True))):
            with self.subTest(project):
                said = ""
                with fault, contextlib.redirect_stderr(io.StringIO()):
                    try:
                        pd.record(self.root, project, text="The workshop starts at ten", owner="alice",
                                  actor=ACTOR, viewer=ACTOR_UID)
                    except pd.DecisionListError as exc:
                        said = str(exc)
                    except OSError as exc:
                        self.fail(f"the filesystem error reached the operator bare: {exc}")
                listed = self.named(project)
                self.assertTrue(listed, said)
                for words in (f"decision list {listed} was created and named", "no decision was recorded",
                              "No space left on device", "Run the same command again"):
                    self.assertIn(words, said)
                self.record(project, "The workshop starts at ten", owner="alice")
                self.assertEqual([r["item_text"] for r in self.s.rows(str(listed))], ["The workshop starts at ten"])

    def test_a_first_record_killed_in_the_birth_leaves_no_decision_outside_a_named_list(self):
        """Talos T127 (R3): a process killed while the list is being born leaves no file holding the decision, and
        no list data file without the list that names it."""
        secret = "SECRET-KILLED decision at the birth"
        runner = (
            "import os, signal, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from lib import project_decisions as pd\n"
            "real = pd._tool\n"
            "class Killed:\n"
            "    @staticmethod\n"
            "    def freshen_many(*a, **k):\n"
            "        os.kill(os.getpid(), signal.SIGKILL)\n"
            "pd._tool = lambda name: Killed if name == 'tropo-rebuild-index' else real(name)\n"
            "pd.record(sys.argv[2], sys.argv[3], text=sys.argv[4], owner='alice', actor=sys.argv[5], viewer=sys.argv[6])\n")
        done = subprocess.run([sys.executable, "-B", "-c", runner, str(TOOLS), str(self.root), PROJECT, secret, ACTOR,
                               ACTOR_UID], cwd=self.root, capture_output=True, text=True, env=self.s.env(), timeout=600)
        self.assertEqual(done.returncode, -9, f"the record was not killed in the birth: {done.stdout}{done.stderr}")
        holding = sorted(p.relative_to(self.root).as_posix() for p in (self.root / "vault").rglob("*")
                         if p.is_file() and secret.encode() in p.read_bytes())
        self.assertEqual(holding, [], "a killed first record left its decision in a file")
        unnamed = [p.name for p in (self.root / "vault" / "lists").glob("*.jsonl")
                   if governed_path_missing(self.root, p.stem)]
        self.assertEqual(unnamed, [], "a killed first record left a list data file no list names")

    def test_a_birth_that_fails_leaves_no_list_no_field_and_no_data_file(self):
        """The birth's one transaction fails: the data file written for the row is removed, so the refusal's
        "Nothing was written" is true."""
        pd = self.pd()
        real_tool = pd._tool

        class FailingFreshen:
            @staticmethod
            def freshen_many(*_args, **_kwargs):
                return 1

        def tool(name):
            return FailingFreshen if name == "tropo-rebuild-index" else real_tool(name)

        before = (_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists"))
        with mock.patch.object(pd, "_tool", side_effect=tool), self.assertRaises(pd.DecisionListError) as caught:
            pd.record(self.root, PROJECT, text="The workshop starts at ten", owner="alice", actor=ACTOR,
                      viewer=ACTOR_UID)
        self.assertIn("Nothing was written", str(caught.exception))
        self.assertEqual((_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists")), before,
                         "a birth that failed left a file behind")
        self.assertIsNone(self.named(PROJECT))

    def test_CONTROL_show_after_the_first_record_reads_the_named_list(self):
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        shown = self.show_json(PROJECT)
        self.assertEqual(shown.get("decision_list"), self.named(PROJECT))
        self.assertEqual([r["item_text"] for r in shown["rows"]], ["The workshop starts at ten"])


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC22, the record and show half
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class DecisionDates(_Case):
    """AC22 (record and show half): record writes item_accepted_at once from the UTC clock (ISO 8601
    with Z), takes no timestamp from the caller, and a later edit leaves it intact; show, text and
    JSON, exposes the in-force period, and a row with no recorded start or end shows unknown, never
    the filing clock or the last edit. Replacement (item_superseded_at) is a later step."""

    def test_record_stamps_item_accepted_at_from_the_utc_clock(self):
        project, listed = self.project_with_list("Clock Show")
        before = datetime.now(timezone.utc) - timedelta(microseconds=1)
        self.record(project, "Doors at nine", owner="alice")
        after = datetime.now(timezone.utc)
        stamp = self.s.rows(listed)[0].get("item_accepted_at")
        self.assertIsNotNone(stamp, "record wrote no item_accepted_at")
        self.assertRegex(stamp, STAMP)
        moment = list_rows.parse_stamp(stamp)
        self.assertTrue(before <= moment <= after, f"{stamp} is not between {before} and {after}")

    def test_a_controlled_clock_is_the_stamp_exactly(self):
        project, listed = self.project_with_list("Fixed Clock Show")
        pd = self.pd()
        self.needs(pd, "record", "_utc_now")
        fixed = datetime(2026, 12, 7, 9, 30, 15, 250000, tzinfo=timezone.utc)
        with mock.patch.object(pd, "_utc_now", return_value=fixed), \
                contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, project, text="Doors at ten", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        stamp = self.s.rows(listed)[0]["item_accepted_at"]
        self.assertRegex(stamp, STAMP)
        self.assertEqual(list_rows.parse_stamp(stamp), fixed)

    def test_the_record_gesture_takes_no_timestamp_from_the_caller(self):
        proc = self.ok(self.s.project("decisions", PROJECT, "record", "--help"))
        flags = set(re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", proc.stdout))
        self.assertEqual(flags, {"--help", "--text", "--owner", "--why", "--as"})

    def test_a_later_edit_leaves_the_period_intact(self):
        project, listed = self.project_with_list("Edit Show")
        self.record(project, "Doors at nine", owner="alice")
        stamp = self.s.rows(listed)[0]["item_accepted_at"]
        self.ok(self.s.lst("set", listed, "r1", "--field", "item_text=Doors at half nine", "--as", ACTOR))
        row = self.s.rows(listed)[0]
        self.assertEqual(row["item_text"], "Doors at half nine", "the control edit did not land")
        self.assertEqual(row.get("item_accepted_at"), stamp)
        before = _sha(self.s.data_path(listed))
        proc = self.s.lst("set", listed, "r1", "--field", "item_accepted_at=2020-01-01T00:00:00Z", "--as", ACTOR)
        self.assertNotEqual(proc.returncode, 0, "a typed item_accepted_at was accepted")
        self.assertIn("item_accepted_at", proc.stdout + proc.stderr)
        self.assertEqual(_sha(self.s.data_path(listed)), before)
        period = {r["item_id"]: r for r in self.show_json(project)["rows"]}["r1"].get("in_force")
        self.assertEqual(period, {"from": stamp, "to": "open"})

    def test_show_exposes_the_in_force_period_in_text_and_json(self):
        project, listed = self.project_with_list("Period Show")
        self.record(project, "Doors at nine", owner="alice")
        start = self.s.rows(listed)[0]["item_accepted_at"]
        rows = self.s.rows(listed) + [
            {"item_id": "r2", "item_text": "Doors at eight", "item_owner": "alice", "item_status": "superseded",
             "item_accepted_at": "2026-11-01T10:00:00.000000Z", "item_superseded_at": "2026-11-20T12:00:00.000000Z"},
            {"item_id": "r3", "item_text": "Doors at seven", "item_owner": "alice", "item_status": "proposed",
             "item_relates_to": "r1"},
            {"item_id": "r4", "item_text": "Doors at six", "item_owner": "alice", "item_status": "declined"},
        ]
        self.plant(listed, rows)
        by_id = {r["item_id"]: r for r in self.show_json(project)["rows"]}
        self.assertEqual(by_id["r1"].get("in_force"), {"from": start, "to": "open"})
        self.assertEqual(by_id["r2"].get("in_force"),
                         {"from": "2026-11-01T10:00:00.000000Z", "to": "2026-11-20T12:00:00.000000Z"})
        self.assertIsNone(by_id["r3"].get("in_force"), "a proposal was given an in-force period")
        self.assertIsNone(by_id["r4"].get("in_force"), "a declined row was given an in-force period")
        out = self.ok(self.s.project("decisions", project, "show")).stdout
        self.assertIn(f"in force: {start} to open", out)
        self.assertIn("in force: 2026-11-01T10:00:00.000000Z to 2026-11-20T12:00:00.000000Z", out)

    def test_a_row_with_no_recorded_start_or_end_shows_unknown_never_the_filing_clock(self):
        project, listed = self.project_with_list("Legacy Show")
        self.plant(listed, [
            {"item_id": "r1", "item_text": "Doors at nine", "item_owner": "alice", "item_status": "accepted",
             "item_added_date": "2026-11-03", "item_changed_at": "2026-11-04T08:00:00.000000Z"},
            {"item_id": "r2", "item_text": "Doors at eight", "item_owner": "alice", "item_status": "superseded",
             "item_accepted_at": "2026-10-01T10:00:00.000000Z", "item_added_date": "2026-09-30",
             "item_changed_at": "2026-11-05T08:00:00.000000Z"},
        ])
        by_id = {r["item_id"]: r for r in self.show_json(project)["rows"]}
        self.assertEqual(by_id["r1"].get("in_force"), {"from": "unknown", "to": "open"})
        self.assertEqual(by_id["r2"].get("in_force"), {"from": "2026-10-01T10:00:00.000000Z", "to": "unknown"})
        out = self.ok(self.s.project("decisions", project, "show")).stdout
        self.assertIn("in force: unknown to open", out)
        self.assertIn("in force: 2026-10-01T10:00:00.000000Z to unknown", out)
        for clock in ("2026-11-03", "2026-11-04T08", "2026-11-05T08", "2026-09-30"):
            self.assertNotIn(f"in force: {clock}", out)
            self.assertNotIn(f"to {clock}", out)

    def test_CONTROL_a_row_with_a_recorded_start_shows_it(self):
        project, listed = self.project_with_list("Recorded Show")
        self.plant(listed, [{"item_id": "r1", "item_text": "Doors at nine", "item_owner": "alice",
                             "item_status": "accepted", "item_accepted_at": "2026-11-03T09:00:00.000000Z",
                             "item_added_date": "2026-11-03"}])
        by_id = {r["item_id"]: r for r in self.show_json(project)["rows"]}
        self.assertEqual(by_id["r1"].get("in_force"), {"from": "2026-11-03T09:00:00.000000Z", "to": "open"})


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Mike's authority boundary: a project gesture acts inside the named project only
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class RowsResolveThroughTheNamedProjectOnly(_Case):
    """Row ids are resolved only through the named project's own decision list. Two projects whose
    lists share row ids: a gesture on one leaves the other's list and record byte-identical."""

    def _two(self) -> tuple:
        self.record(PROJECT, "Spring venue is the north hall", owner="alice")
        self.record(PROJECT, "Spring lunch is soup", owner="alice")
        self.record(SIBLING, "Summer venue is the meadow", owner="bob")
        self.record(SIBLING, "Summer lunch is a barbecue", owner="bob")
        spring, summer = str(self.named(PROJECT)), str(self.named(SIBLING))
        self.assertNotEqual(spring, summer)
        self.assertEqual([r["item_id"] for r in self.s.rows(spring)], [r["item_id"] for r in self.s.rows(summer)],
                         "the fixture's two lists must share their row ids")
        return spring, summer

    def _bytes(self, project_uid: str, list_uid: str) -> tuple:
        return (self.s.record_path(project_uid).read_bytes(), self.s.record_path(list_uid).read_bytes(),
                self.s.data_path(list_uid).read_bytes())

    def test_a_record_in_one_project_leaves_the_other_byte_identical(self):
        spring, summer = self._two()
        other = self._bytes(SIBLING, summer)
        self.record(PROJECT, "Spring tickets cost five", owner="alice")
        self.assertEqual(self._bytes(SIBLING, summer), other)
        self.assertEqual(len(self.s.rows(spring)), 3)

    def test_show_reads_only_the_named_projects_rows(self):
        self._two()
        texts = [r["item_text"] for r in self.show_json(PROJECT)["rows"]]
        self.assertEqual(texts, ["Spring venue is the north hall", "Spring lunch is soup"])

    def test_CONTROL_the_same_record_in_the_other_project_changes_only_that_one(self):
        spring, summer = self._two()
        mine = self._bytes(PROJECT, spring)
        self.record(SIBLING, "Summer tickets cost five", owner="bob")
        self.assertEqual(self._bytes(PROJECT, spring), mine)
        self.assertEqual(len(self.s.rows(summer)), 3)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Step 1's lock discipline, held on the decisions write
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class RecordTakesTheListLockForTheWriteOnly(_Case):
    """A decisions-list write takes this list's own lock for the read, change and replacement only;
    the index refresh runs after it. Two lists never wait on each other."""

    def _lock_path(self, list_uid: str) -> Path:
        return self.root / LOCK_DIR_REL / f"list-{list_uid}.lock"

    @contextlib.contextmanager
    def _holding(self, list_uid: str):
        path = self._lock_path(list_uid)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _state(self, list_uid: str) -> str:
        path = self._lock_path(list_uid)
        if not path.exists():
            return "free"
        fd = os.open(str(path), os.O_RDWR, 0o644)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return "held"
            fcntl.flock(fd, fcntl.LOCK_UN)
            return "free"
        finally:
            os.close(fd)

    def _pd(self):
        pd = self.pd()
        self.needs(pd, "record", "LOCK_TIMEOUT_S", "_list_lock", "_refresh_index", "DecisionListError")
        return pd

    def test_a_held_list_lock_refuses_the_write_loudly_and_writes_nothing(self):
        project, listed = self.project_with_list("Locked Show")
        pd = self._pd()
        before = _sha(self.s.data_path(listed))
        with self._holding(listed), mock.patch.object(pd, "LOCK_TIMEOUT_S", 0.5):
            with self.assertRaises(pd.DecisionListError) as caught:
                pd.record(self.root, project, text="Doors at nine", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        self.assertIn(listed, str(caught.exception))
        self.assertIn("not written", str(caught.exception))
        self.assertEqual(_sha(self.s.data_path(listed)), before)

    def test_CONTROL_another_lists_held_lock_does_not_stop_the_write(self):
        project, listed = self.project_with_list("Free Show")
        _other, theirs = self.project_with_list("Busy Show")
        pd = self._pd()
        with self._holding(theirs), mock.patch.object(pd, "LOCK_TIMEOUT_S", 0.5), \
                contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, project, text="Doors at nine", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        self.assertEqual([r["item_text"] for r in self.s.rows(listed)], ["Doors at nine"])

    def test_a_writer_landing_between_planning_and_the_lock_keeps_its_row(self):
        project, listed = self.project_with_list("Race Show")
        pd = self._pd()
        real = pd._list_lock
        fired = []

        @contextlib.contextmanager
        def late(*args, **kwargs):
            if not fired:
                fired.append(True)
                self.record(project, "Another writer's decision", owner="bob")
            with real(*args, **kwargs):
                yield

        with mock.patch.object(pd, "_list_lock", late), contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, project, text="This writer's decision", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        rows = self.s.rows(listed)
        self.assertEqual(sorted(r["item_text"] for r in rows),
                         ["Another writer's decision", "This writer's decision"])
        self.assertEqual(len({r["item_id"] for r in rows}), 2, "two rows share an id")

    def test_CONTROL_a_writer_alone_lands_one_row(self):
        project, listed = self.project_with_list("Calm Show")
        pd = self._pd()
        with contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, project, text="This writer's decision", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        self.assertEqual([r["item_text"] for r in self.s.rows(listed)], ["This writer's decision"])

    def test_the_lock_is_free_during_the_index_refresh(self):
        project, listed = self.project_with_list("Scope Show")
        pd = self._pd()
        seen = []
        real_refresh = pd._refresh_index

        def probe(*args, **kwargs):
            seen.append(("refresh", self._state(listed)))
            return real_refresh(*args, **kwargs)

        with mock.patch.object(pd, "_refresh_index", probe), contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, project, text="Doors at nine", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        self.assertEqual(seen, [("refresh", "free")])

    def test_CONTROL_the_lock_is_held_while_the_file_is_replaced(self):
        project, listed = self.project_with_list("Held Show")
        pd = self._pd()
        seen = []
        real_write = pd.list_rows.write_rows

        def probe(path, rows):
            if Path(path).stem == listed:
                seen.append(("write", self._state(listed)))
            return real_write(path, rows)

        with mock.patch.object(pd.list_rows, "write_rows", probe), contextlib.redirect_stderr(io.StringIO()):
            pd.record(self.root, project, text="Doors at nine", owner="alice", actor=ACTOR, viewer=ACTOR_UID)
        self.assertEqual(seen, [("write", "held")])


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Independent read of de46311d96, findings F1 to F5 (coordinator's order of 7 December)
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class _EditabilityCases:
    """F1, and AC4 as amended ("the destination's write eligibility"): `record` applies the editability
    rule `adopt` and `link` apply (lib/work_graph require_editable_work_source, and adopt's read-only
    check) before creating a list or writing a row, refuses with the reason, and writes nothing. An
    archived project refuses even when it already names its list; an existing list must be writable
    too. Run inside RecordAndShow, whose command is AC4's."""

    def _state(self) -> tuple:
        return (_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists"),
                _snapshot(self.root / "projects"))

    def _edit(self, uid: str, line: str, *, replace: str | None = None) -> None:
        path = self.s.record_path(uid)
        text = path.read_text(encoding="utf-8")
        if replace:
            text, n = re.subn(rf"^{replace}:.*$", line, text, count=1, flags=re.M)
            self.assertEqual(n, 1)
        else:
            end = text.index("\n---", 3)
            text = text[:end] + "\n" + line + text[end:]
        path.write_text(text, encoding="utf-8")

    def _refused(self, project: str, *reasons: str) -> None:
        before = self._state()
        proc = self.record(project, "A decision the project cannot take", owner="alice", ok=False)
        self.assertNotEqual(proc.returncode, 0, f"record wrote into a project it may not edit:\n{proc.stdout}")
        self.assertTrue(any(reason in proc.stderr for reason in reasons), f"none of {reasons} in: {proc.stderr}")
        self.assertIn("Nothing was written", proc.stderr)
        self.assertEqual(self._state(), before, "a refused record wrote something")

    def test_an_archived_project_is_refused(self):
        self._edit(PROJECT, "state: archived", replace="state")
        self._refused(PROJECT, "archived")

    def test_an_archived_project_is_refused_even_when_it_names_its_list(self):
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        self._edit(PROJECT, "state: archived", replace="state")
        self._refused(PROJECT, "archived")

    def test_a_read_only_project_record_is_refused_and_keeps_its_mode(self):
        path = self.s.record_path(PROJECT)
        os.chmod(path, 0o444)
        self.addCleanup(os.chmod, path, 0o644)
        self._refused(PROJECT, "read-only")
        self.assertEqual(path.stat().st_mode & 0o777, 0o444)

    def test_a_mounted_project_record_is_refused(self):
        # The viewer projection already hides a mounted record from this caller, so the access check (which
        # runs first, ruling 4) refuses it with the neutral sentence; the editability rule says "mounted".
        self._edit(PROJECT, "mount_uid: 'aaaa0000aaaa'")
        self._refused(PROJECT, "mounted", "unavailable to this caller")

    def test_a_writable_project_with_a_read_only_list_is_refused(self):
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        data = self.s.data_path(str(self.named(PROJECT)))
        os.chmod(data, 0o444)
        self.addCleanup(os.chmod, data, 0o644)
        self._refused(PROJECT, "read-only")
        self.assertEqual(data.stat().st_mode & 0o777, 0o444)

    def _list_status(self, value: str) -> str:
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        listed = str(self.named(PROJECT))
        text = self.s.record_path(listed).read_text(encoding="utf-8")
        self._edit(listed, f"status: {value}", replace="status" if re.search(r"^status:", text, re.M) else None)
        self.s.freshen([listed])
        return listed

    def test_a_list_whose_status_is_archived_is_refused(self):
        """Independent read F6: the list's own status, by the same rule as the project's."""
        self._list_status("archived")
        self._refused(PROJECT, "archived")

    def test_a_list_whose_status_is_locked_is_refused(self):
        self._list_status("locked")
        self._refused(PROJECT, "locked")

    def test_CONTROL_an_active_writable_local_project_records(self):
        self.record(PROJECT, "The workshop starts at ten", owner="alice")
        self.assertEqual([r["item_text"] for r in self.s.rows(str(self.named(PROJECT)))],
                         ["The workshop starts at ten"])


class RecordTakesTheIndexLockOnlyToCreate(_Case):
    """F2: `record` on a project that already names its list never waits for the Studio's index write
    lock (it checks, and takes that lock only to create a missing list, checking again under it)."""

    @contextlib.contextmanager
    def _index_locked(self):
        from lib import index_surfaces
        path = self.root / index_surfaces.INDEX_LOCK_RELATIVE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)

    def _lands_while_locked(self, project: str, text: str) -> bool:
        """Start a record while the index lock is held; report whether its row lands within 25 seconds."""
        argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root), "--as", ACTOR,
                "decisions", project, "record", "--text", text, "--owner", "alice"]
        import time
        with self._index_locked():
            proc = subprocess.Popen(argv, cwd=self.root, env=self.s.env(), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            landed = False
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline and not landed:
                listed = self.named(project)
                landed = bool(listed) and any(r.get("item_text") == text
                                              for r in list_rows.read_rows(self.s.data_path(str(listed))))
                if not landed:
                    time.sleep(0.5)
        out, err = proc.communicate(timeout=600)
        self.assertEqual(proc.returncode, 0, out + err)
        return landed

    def test_a_project_that_names_its_list_records_while_the_index_lock_is_held(self):
        project, _listed = self.project_with_list("Busy Index Show")
        self.assertTrue(self._lands_while_locked(project, "Doors at nine"),
                        "record waited for the Studio's index lock on a project that already names its list")

    def test_CONTROL_a_project_with_no_list_waits_for_the_index_lock_to_create_it(self):
        self.assertFalse(self._lands_while_locked(PROJECT, "Doors at nine"),
                         "a list was created without the index lock")
        self.assertEqual(len(self.s.decision_lists_of(PROJECT)), 1)


class StatusesOutsideTheFour(_Case):
    """F5: a plain tropo-list write may give a decisions row a status outside the four, or none. It is
    not refused (warn-safe, deb77758): it warns loudly, naming the row and the four statuses, and
    `decisions show` and its JSON keep the row's recorded dates whatever its status says."""

    FOUR = "proposed, accepted, superseded, declined"

    def test_done_on_a_decision_warns_naming_the_row_and_the_four(self):
        project, listed = self.project_with_list("Done Show")
        self.record(project, "Doors at nine", owner="alice")
        proc = self.ok(self.s.lst("done", listed, "r1", "--as", ACTOR))
        self.assertIn("[WARN]", proc.stderr)
        self.assertIn("r1", proc.stderr)
        self.assertIn(self.FOUR, proc.stderr)

    def test_a_row_added_with_no_status_warns(self):
        _project, listed = self.project_with_list("Bare Show")
        proc = self.ok(self.s.lst("add", listed, "--text", "Doors at nine", "--as", ACTOR))
        self.assertIn("[WARN]", proc.stderr)
        self.assertIn(self.FOUR, proc.stderr)

    def test_CONTROL_a_status_among_the_four_is_not_warned(self):
        _project, listed = self.project_with_list("Proper Show")
        proc = self.ok(self.s.lst("add", listed, "--text", "Doors at nine", "--field", "item_status=proposed",
                                  "--as", ACTOR))
        self.assertNotIn(self.FOUR, proc.stderr)
        self.assertNotIn("[WARN]", proc.stderr)

    def test_show_keeps_the_recorded_dates_whatever_the_status_says(self):
        project, listed = self.project_with_list("Kept Show")
        self.record(project, "Doors at nine", owner="alice")
        stamp = self.s.rows(listed)[0]["item_accepted_at"]
        self.ok(self.s.lst("done", listed, "r1", "--as", ACTOR))
        row = {r["item_id"]: r for r in self.show_json(project)["rows"]}["r1"]
        self.assertEqual(row.get("item_status"), "done")
        self.assertEqual(row.get("item_accepted_at"), stamp, "the JSON dropped the recorded start")
        out = self.ok(self.s.project("decisions", project, "show")).stdout
        self.assertIn(stamp, out, "the text dropped the recorded start")

    def test_CONTROL_an_accepted_row_shows_its_period(self):
        project, listed = self.project_with_list("Plain Kept Show")
        self.record(project, "Doors at nine", owner="alice")
        stamp = self.s.rows(listed)[0]["item_accepted_at"]
        row = {r["item_id"]: r for r in self.show_json(project)["rows"]}["r1"]
        self.assertEqual(row.get("in_force"), {"from": stamp, "to": "open"})


class _AccessCases:
    """Argus A225's ruling 4 (decision-check-access-and-refresh.md) and AC4 as amended: `show` resolves
    the caller's read access to the named project and its named list before printing any row, text or
    JSON, and applies source disclosure to source-derived fields; `record` checks the caller's access to
    project and list before any row or lazy list creation, and a refused call leaves no partial effect.
    The audience is the real viewer projection the board and `link` use, built here as the board's own
    visibility test builds it: a private group holding one principal. Run inside RecordAndShow.

    THE CASES: a permitted caller; a caller outside the project's audience; a caller who can see the
    project and not its list; a caller who keeps the list but not a cited source; a permitted first
    record with no list yet."""

    INSIDE = "aaaa0000a0a1"    # a member of the private group
    OUTSIDE = "aaaa0000b0b1"   # not a member

    def _access_setup(self) -> None:
        for uid, title, cls in ((self.INSIDE, "Inside principal", "agent"), (self.OUTSIDE, "Outside principal", "human")):
            (self.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: '{uid}'\ntype: principal\ntitle: {title}\nowner: {ACTOR}\nprincipal_class: {cls}\n"
                f"status: active\nstate: active\nextraction_scope: ship\nschema_version: 2\n---\n\nPrincipal.\n",
                encoding="utf-8")
        self.s.freshen([self.INSIDE, self.OUTSIDE])
        # PROJECT is public; its decision list, made by a first record, is then made private.
        self._scope(PROJECT, "ship")
        self.record(PROJECT, "The secret venue is the boathouse", owner="alice")
        self.listed = str(self.named(PROJECT))

    def _scope(self, uid: str, scope: str) -> None:
        path = self.s.record_path(uid)
        text = path.read_text(encoding="utf-8")
        text, n = re.subn(r"^extraction_scope:.*$", f"extraction_scope: {scope}", text, count=1, flags=re.M)
        if not n:
            end = text.index("\n---", 3)
            text = text[:end] + f"\nextraction_scope: {scope}" + text[end:]
        path.write_text(text, encoding="utf-8")

    def _projection(self):
        from lib.viewer_projection import SourceGraphSource, ViewerProjection
        from tests.test_viewer_projection import _group, _principal, build_resolver
        resolver, _ = build_resolver([_group("deadbeef", "private", members=[self.INSIDE])],
                                     [_principal(self.INSIDE), _principal(self.OUTSIDE)])
        return ViewerProjection(SourceGraphSource(self.root), resolver=resolver,
                                legacy_segment_aliases={"private": "deadbeef"})

    def _main(self, caller: str, *args, project: str = PROJECT) -> tuple:
        """tropo-project.py's own main, in this process, under the built projection: (exit, stdout, stderr)."""
        from lib.project_inbox import _tool
        from lib.viewer_projection import ViewerProjection
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ViewerProjection, "from_repo_root", return_value=self._projection()), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(["--studio", str(self.root), "--as", caller, "decisions", project, *args])
        return code, out.getvalue(), err.getvalue()

    def _state(self) -> tuple:
        return (_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists"),
                _snapshot(self.root / "projects"))

    def _no_leak(self, code, out, err) -> None:
        self.assertNotEqual(code, 0, f"the caller was shown or let write:\n{out}")
        self.assertEqual(out.strip(), "", "a refused call printed on stdout")
        for secret in ("boathouse", self.listed):
            self.assertNotIn(secret, out + err, f"a refusal disclosed {secret!r}")
        self.assertIn("unavailable to this caller", err)

    def test_CONTROL_a_permitted_caller_sees_the_rows_in_text_and_json(self):
        self._access_setup()
        self._scope(self.listed, "private")
        code, out, err = self._main(self.INSIDE, "show")
        self.assertEqual(code, 0, err)
        self.assertIn("boathouse", out)
        code, out, err = self._main(self.INSIDE, "show", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual([r["item_text"] for r in json.loads(out)["rows"]], ["The secret venue is the boathouse"])

    def test_CONTROL_a_permitted_caller_records(self):
        self._access_setup()
        self._scope(self.listed, "private")
        code, out, err = self._main(self.INSIDE, "record", "--text", "Doors at nine", "--owner", "alice")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.s.rows(self.listed)), 2)

    def test_a_caller_outside_the_projects_audience_is_refused_text_and_json(self):
        self._access_setup()
        self._scope(PROJECT, "private")
        self._scope(self.listed, "private")
        before = self._state()
        for args in (("show",), ("show", "--json")):
            self._no_leak(*self._main(self.OUTSIDE, *args))
        self._no_leak(*self._main(self.OUTSIDE, "record", "--text", "Doors at nine", "--owner", "alice"))
        self.assertEqual(self._state(), before, "a refused call wrote something")

    def test_a_caller_who_sees_the_project_and_not_its_list_is_refused_text_and_json(self):
        self._access_setup()
        self._scope(self.listed, "private")
        before = self._state()
        for args in (("show",), ("show", "--json")):
            self._no_leak(*self._main(self.OUTSIDE, *args))
        self._no_leak(*self._main(self.OUTSIDE, "record", "--text", "Doors at nine", "--owner", "alice"))
        self.assertEqual(self._state(), before, "a refused call wrote something")

    def test_a_caller_outside_a_project_with_no_list_creates_none(self):
        self._access_setup()
        self._scope(SIBLING, "private")
        before = self._state()
        code, out, err = self._main(self.OUTSIDE, "record", "--text", "Doors at nine", "--owner", "alice",
                                    project=SIBLING)
        self.assertNotEqual(code, 0, out)
        self.assertIn("unavailable to this caller", err)
        self.assertEqual(self._state(), before, "a refused first record created a list")
        self.assertEqual(self.s.decision_lists_of(SIBLING), [])
        # The library refuses on its own, not only behind the command's check of the name (independent read F4).
        from lib.viewer_projection import ViewerProjection
        pd = self.pd()
        with mock.patch.object(ViewerProjection, "from_repo_root", return_value=self._projection()), \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(pd.DecisionListError) as caught:
                pd.record(self.root, SIBLING, text="Doors at nine", owner="alice", actor=ACTOR, viewer=self.OUTSIDE)
        self.assertIn("unavailable to this caller", str(caught.exception))
        self.assertEqual(self._state(), before, "a refused first record created a list")

    def test_CONTROL_a_permitted_first_record_with_no_list_yet_succeeds(self):
        self._access_setup()
        self._scope(SIBLING, "private")
        code, out, err = self._main(self.INSIDE, "record", "--text", "Doors at nine", "--owner", "alice",
                                    project=SIBLING)
        self.assertEqual(code, 0, err)
        listed = self.s.front(SIBLING).get("decision_list")
        self.assertTrue(listed)
        self.assertEqual(self.s.front(str(listed)).get("extraction_scope"), "private",
                         "the new list was not given the project's audience")
        code, out, err = self._main(self.INSIDE, "show", "--json", project=SIBLING)
        self.assertEqual(code, 0, err)
        self.assertEqual([r["item_text"] for r in json.loads(out)["rows"]], ["Doors at nine"])

    def _cited_row(self, source: str) -> None:
        rows = self.s.rows(self.listed) + [{
            "item_id": "r9", "item_text": "Move the venue to the marina", "item_owner": "alice",
            "item_status": "proposed", "item_relates_to": "r1", "item_why": "Per the confidential lease memo",
            "item_evidence": {"source": source, "first_line": 1, "last_line": 2,
                              "lines_sha256": "4" * 64, "source_sha256": "5" * 64}}]
        self.plant(self.listed, rows)

    def test_a_caller_who_keeps_the_list_but_not_a_cited_source_sees_no_restricted_fact(self):
        self._access_setup()
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        self._cited_row(source)
        for args in (("show",), ("show", "--json")):
            code, out, err = self._main(self.OUTSIDE, *args)
            self.assertEqual(code, 0, err)
            for secret in ("marina", "confidential", "Confidential", source, '"first_line"'):
                self.assertNotIn(secret, out, f"{' '.join(args)} disclosed {secret!r}")
            self.assertIn("boathouse", out, "the caller lost a row that cites nothing")
        row = {r["item_id"]: r for r in json.loads(self._main(self.OUTSIDE, "show", "--json")[1])["rows"]}["r9"]
        self.assertEqual([k for k in SEVEN if k not in row], [], "a withheld row lost its keys")
        self.assertEqual((row["item_text"], row["item_why"], row["item_evidence"]), (None, None, None))
        self.assertEqual(row["item_relates_to"], "r1")

    def test_CONTROL_a_caller_who_may_see_the_cited_source_sees_the_row(self):
        self._access_setup()
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        self._cited_row(source)
        code, out, err = self._main(self.INSIDE, "show", "--json")
        self.assertEqual(code, 0, err)
        row = {r["item_id"]: r for r in json.loads(out)["rows"]}["r9"]
        self.assertEqual(row["item_text"], "Move the venue to the marina")
        self.assertEqual(row["item_evidence"]["source"], source)
        self.assertIn("marina", self._main(self.INSIDE, "show")[1])

    # -- the list tool reads a decisions list under the same disclosure (independent read F1) ------------------

    def _list_main(self, *argv: str) -> tuple:
        """The scratch Studio's own tropo-list.py main, in this process, under the built projection."""
        import importlib.util
        from lib.viewer_projection import ViewerProjection
        path = self.s.tools / "tropo-list.py"
        spec = importlib.util.spec_from_file_location("_tropo_list_in_scratch", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ViewerProjection, "from_repo_root", return_value=self._projection()), \
                mock.patch.object(sys, "argv", [str(path), *argv]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = module.main()
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    SECRETS = ("marina", "confidential", "Confidential", "first_line")

    #: Every tropo-list view of a list (show, --json, --open, --stale, render), as `--as` the caller.
    VIEWS = (("show",), ("show", "--json"), ("show", "--open"), ("show", "--stale"), ("render",))

    def _views(self, caller=None) -> list:
        return [(view[0], self.listed, *view[1:], *(("--as", caller) if caller else ())) for view in self.VIEWS]

    def test_every_tropo_list_view_refuses_a_caller_who_may_not_read_the_list_or_its_project(self):
        """Talos T127, decision 1: the one gate checks the list AND its project before any row, as `decisions
        show` does, and a reader named by no `--as` is refused too."""
        self._access_setup()
        self._scope(self.listed, "private")
        for argv in self._views(self.OUTSIDE) + self._views():
            with self.subTest(argv=" ".join(argv[:1] + argv[2:])):
                code, out, err = self._list_main(*argv)
                self.assertNotEqual(code, 0, f"tropo-list {' '.join(argv)} read a list its caller may not:\n{out}")
                self.assertNotIn("boathouse", out + err)
                self.assertIn("unavailable to this caller", out + err)

    def test_a_decision_row_never_joins_the_record_it_names(self):
        """Talos T127, decision 2: no view joins the live title, status, owner or uid of the record a decision
        row names in `item_record`, for any caller."""
        self._access_setup()
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        self.plant(self.listed, self.s.rows(self.listed) + [
            {"item_id": "r7", "item_text": "Venue per the memo", "item_owner": "alice", "item_status": "accepted",
             "item_record": source}])
        for caller in (self.OUTSIDE, self.INSIDE):
            for argv in self._views(caller):
                with self.subTest(caller=caller, argv=" ".join(argv[:1] + argv[2:3])):
                    code, out, err = self._list_main(*argv)
                    self.assertEqual(code, 0, err)
                    for leak in ("Confidential", source, "(document)", "record:", "RECORD NOT FOUND"):
                        self.assertNotIn(leak, out, f"tropo-list {' '.join(argv)} joined the named record ({leak!r})")
            for args in (("show",), ("show", "--json")):
                code, out, err = self._main(caller, *args)
                self.assertEqual(code, 0, err)
                self.assertNotIn(source, out)
        self.assertIn("Venue per the memo", self._list_main("show", self.listed, "--as", self.OUTSIDE)[1],
                      "the decision's own words were lost with the join")

    def test_tropo_list_show_withholds_a_cited_source_the_caller_may_not_see(self):
        self._access_setup()
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        self._cited_row(source)
        for argv in self._views(self.OUTSIDE):
            with self.subTest(argv=" ".join(argv[:1] + argv[2:])):
                code, out, err = self._list_main(*argv)
                self.assertEqual(code, 0, err)
                for secret in self.SECRETS + (source,):
                    self.assertNotIn(secret, out, f"tropo-list {' '.join(argv)} disclosed {secret!r}")
                if "--stale" not in argv:   # --stale lists rows whose record is finished; these name none
                    self.assertIn("boathouse", out, "the caller lost a row that cites nothing")
        row = {r["item_id"]: r for r in json.loads(
            self._list_main("show", self.listed, "--json", "--as", self.OUTSIDE)[1])["rows"]}["r9"]
        self.assertEqual((row["item_text"], row["item_why"], row["item_evidence"]), (None, None, None))
        self.assertEqual(row["item_relates_to"], "r1")
        self.assertTrue(row.get("withheld"))

    def test_CONTROL_tropo_list_show_shows_the_cited_row_to_a_caller_who_may_see_it(self):
        self._access_setup()
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        self._cited_row(source)
        code, out, err = self._list_main("show", self.listed, "--as", self.INSIDE, "--json")
        self.assertEqual(code, 0, err)
        row = {r["item_id"]: r for r in json.loads(out)["rows"]}["r9"]
        self.assertEqual(row["item_text"], "Move the venue to the marina")
        self.assertEqual(row["item_evidence"]["source"], source)
        self.assertIn("marina", self._list_main("show", self.listed, "--as", self.INSIDE)[1])

    def test_CONTROL_tropo_list_show_of_another_kind_of_list_is_unchanged(self):
        self._access_setup()
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        plain = self.new_list("Plain notes")
        self.plant(plain, [{"item_id": "r1", "item_text": "Move the venue to the marina", "item_why": "Per the memo",
                            "item_evidence": {"source": source, "first_line": 1, "last_line": 2,
                                              "lines_sha256": "4" * 64, "source_sha256": "5" * 64}}])
        code, out, err = self._list_main("show", plain, "--json")
        self.assertEqual(code, 0, err)
        row = json.loads(out)["rows"][0]
        self.assertNotIn("withheld", row, "a list of another kind was read under the decisions disclosure")
        self.assertEqual((row["item_text"], (row["item_evidence"] or {}).get("source")),
                         ("Move the venue to the marina", source))

    # -- a hidden project and a name that matches nothing are refused alike (independent read F4) -------------

    def test_a_hidden_project_and_a_name_that_matches_nothing_are_refused_alike(self):
        self._access_setup()
        self._scope(PROJECT, "private")
        self._scope(self.listed, "private")
        title = str(self.s.front(PROJECT).get("title"))
        for hidden, nothing in ((title, "No Such Project Title"), (PROJECT, "aaaa0000beef")):
            for args in (("show",), ("show", "--json"), ("record", "--text", "Doors at nine", "--owner", "alice")):
                with self.subTest(named=hidden, args=" ".join(args[:2])):
                    seen = self._main(self.OUTSIDE, *args, project=hidden)
                    none = self._main(self.OUTSIDE, *args, project=nothing)
                    self.assertEqual((seen[0], seen[1], seen[2].replace(hidden, "<name>")),
                                     (none[0], none[1], none[2].replace(nothing, "<name>")),
                                     "a hidden project is refused differently from a name that matches nothing")
                    self.assertIn("unavailable to this caller", seen[2])
                    if hidden == title:
                        self.assertNotIn(PROJECT, seen[1] + seen[2], "the refusal named the hidden project's uid")

    def test_CONTROL_a_permitted_caller_names_the_project_by_title(self):
        self._access_setup()
        title = str(self.s.front(PROJECT).get("title"))
        code, out, err = self._main(self.INSIDE, "show", project=title)
        self.assertEqual(code, 0, err)
        self.assertIn("boathouse", out)

    def test_a_hidden_project_sharing_a_title_changes_nothing_for_the_caller(self):
        """Talos T127, decision 4 (independent read R4): the title is resolved among the projects this caller may
        see only, so a hidden project given the same title is not counted and not revealed."""
        self._access_setup()
        title = str(self.s.front(PROJECT).get("title"))
        by_uid = self._main(self.OUTSIDE, "show", "--json")
        self.assertEqual(by_uid[0], 0, by_uid[2])
        self._scope(SIBLING, "private")
        path = self.s.record_path(SIBLING)
        text, n = re.subn(r"^title:.*$", f"title: {title}", path.read_text(encoding="utf-8"), count=1, flags=re.M)
        self.assertEqual(n, 1)
        path.write_text(text, encoding="utf-8")
        self.s.freshen([SIBLING])
        by_title = self._main(self.OUTSIDE, "show", "--json", project=title)
        self.assertEqual(by_title, by_uid, "a hidden project with the same title changed what the caller is told")


class RecordAndShow(_RecordAndShowCases, _EditabilityCases, _AccessCases, _Case):
    """AC4 (as amended by Argus A225, amendment-review/f0152774be54.after.txt): its command runs the
    record and show cases, the write-eligibility cases and the access and disclosure cases together, so
    every control AC4's evidence names is in this class."""


# ---------------------------------------------------------------------------------------------------------------------
# Step 1 of the build order: the lock and the atomic write (AC1, AC2, AC14 to AC17).
#
# The behaviour landed with task f01526afb440, and its suite (test_list_concurrent_writes_f01526afb440) pins most of it
# under its own class names. The six classes below are the names this spec's verify commands give. Where that suite's
# tests pin a criterion they are reused by subclassing, never copied; where a criterion's behaviour or evidence sentence
# asks for more, the missing test is written here. Every case runs the real tropo-list.py in a scratch Studio built from
# this tree's tools; the faults are planted in that Studio's own copies of the tools, gated by environment variables
# the test sets, and never in this tree.
# ---------------------------------------------------------------------------------------------------------------------

import fnmatch  # noqa: E402
import signal  # noqa: E402
import time  # noqa: E402

import test_list_concurrent_writes_f01526afb440 as lock_tests  # noqa: E402
from test_v1102_slice_f015ead18727 import LIST as WORKING_LIST, _clean_env  # noqa: E402

#: Appended to a scratch Studio's lib/list_rows.py. `write_rows` reaches the rename through the module's `os`, so a
#: stand-in for that name puts a fault exactly between the temporary file, written and synced, and the rename over the
#: data file (LIST_TEST_AT_RENAME=fail raises, =kill kills the writer), or just after the rename and before anything
#: else the gesture does (LIST_TEST_AFTER_RENAME=kill). LIST_TEST_SLOW_REPLACE=<seconds> sleeps after the re-read and
#: before the write, inside the lock, which widens the window a writer without the lock would lose rows in.
LIST_ROWS_FAULTS = '''
import os as _t_os, signal as _t_signal, time as _t_time


class _TestOs:
    def __getattr__(self, name):
        return getattr(_t_os, name)

    def replace(self, src, dst):
        at = _t_os.environ.get("LIST_TEST_AT_RENAME", "")
        if at == "fail":
            raise OSError(5, "injected failure of the rename", str(dst))
        if at == "kill":
            _t_os.kill(_t_os.getpid(), _t_signal.SIGKILL)
        _t_os.replace(src, dst)
        if _t_os.environ.get("LIST_TEST_AFTER_RENAME", "") == "kill":
            _t_os.kill(_t_os.getpid(), _t_signal.SIGKILL)


os = _TestOs()
_t_write_rows = write_rows


def write_rows(path, rows):
    _t_time.sleep(float(_t_os.environ.get("LIST_TEST_SLOW_REPLACE", "0")))
    return _t_write_rows(path, rows)
'''

#: Appended to a scratch Studio's lib/lock_transaction.py: logs when a process asks for a lock and when it holds it
#: (LIST_TEST_TIMING_LOG), and with LIST_TEST_ASK_AFTER=<path> asks only once that file exists. The bound the caller
#: computed is passed through unchanged, so the gate never eats into it.
LOCK_TIMING = '''
import contextlib as _t_contextlib, os as _t_os, time as _t_time

_t_real_lock = exclusive_workspace_lock


def _t_note(what):
    log = _t_os.environ.get("LIST_TEST_TIMING_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(f"{_t_os.getpid()} {what} {_t_time.time():.6f}\\n")


@_t_contextlib.contextmanager
def exclusive_workspace_lock(*args, **kwargs):
    gate = _t_os.environ.get("LIST_TEST_ASK_AFTER")
    if gate:
        deadline = _t_time.monotonic() + 120
        while not _t_os.path.exists(gate) and _t_time.monotonic() < deadline:
            _t_time.sleep(0.01)
    _t_note("asked")
    with _t_real_lock(*args, **kwargs) as held:
        _t_note("got")
        yield held
'''

#: Stands in for a scratch Studio's tropo-emit-event.py: notes the start and end of the emit under the GESTURE's pid
#: (its parent), touches LIST_TEST_EMIT_MARK when it starts, sleeps LIST_TEST_EMIT_DELAY, then runs the real script.
EMIT_TIMING = '''import os, runpy, sys, time
from pathlib import Path
HERE = Path(__file__).resolve().parent


def note(what):
    log = os.environ.get("LIST_TEST_TIMING_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(f"{os.getppid()} {what} {time.time():.6f}\\n")


note("emit-start")
mark = os.environ.get("LIST_TEST_EMIT_MARK")
if mark:
    Path(mark).write_text("emitting", encoding="utf-8")
time.sleep(float(os.environ.get("LIST_TEST_EMIT_DELAY", "0")))
note("emit-slept")
real = HERE / "_timed_tropo-emit-event.py"
sys.argv[0] = str(real)
try:
    runpy.run_path(str(real), run_name="__main__")
finally:
    note("emit-end")
'''


def _plant_list_rows_faults(root: Path) -> None:
    lib = root / "vault" / "tools" / "lib" / "list_rows.py"
    lib.write_text(lib.read_text(encoding="utf-8") + "\n" + LIST_ROWS_FAULTS, encoding="utf-8")


def _plant_timing(root: Path) -> None:
    tools = root / "vault" / "tools"
    lock = tools / "lib" / "lock_transaction.py"
    lock.write_text(lock.read_text(encoding="utf-8") + "\n" + LOCK_TIMING, encoding="utf-8")
    (tools / "tropo-emit-event.py").rename(tools / "_timed_tropo-emit-event.py")
    (tools / "tropo-emit-event.py").write_text(EMIT_TIMING, encoding="utf-8")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class _WorkingFaults(lock_tests._Working):
    """A working list (`list_kind: working`, owner alice) of 35 seeded rows in a scratch Studio whose list_rows carries
    the planted faults. A working list is the kind that sends a change event today."""

    def setUp(self):
        super().setUp()
        _plant_list_rows_faults(self.root)

    def gesture(self, *argv: str, **env: str) -> tuple:
        return lock_tests._Writers(self.root, env=dict(_clean_env(), **env)).run(*argv)

    def leftovers(self) -> list:
        """Everything in vault/lists beside the data file."""
        return sorted(p for p in self.data.parent.iterdir() if p != self.data)


class ConcurrentWritesKeepEveryRow(lock_tests.NoLostRow):
    """AC1. Eight concurrent row additions to one list leave eight new rows; with the lock call removed from the write
    path the class reports FAILED (mutation `lock-call-deleted`).

    Reused: every test of NoLostRow (f01526afb440), real concurrent processes on one list, among them the brief's
    measurement (35 rows, eight concurrent adds, 43 after). Written here: the same eight adds with the re-read-to-replace
    window widened inside the lock, so a write path without the lock loses rows every run rather than most runs."""

    SLOW = "1.0"

    def test_eight_concurrent_adds_land_while_each_replace_is_slow(self):
        _plant_list_rows_faults(self.root)
        writers = lock_tests._Writers(self.root, env=dict(os.environ, LIST_TEST_SLOW_REPLACE=self.SLOW))
        texts = [f"slow row {n}" for n in range(lock_tests.WRITERS)]
        procs = [writers.start("add", self.uid, "--as", "researcher", "--text", t) for t in texts]
        self.assert_every_add_landed(lock_tests._Writers.finish(procs), texts)


class InterruptedWriteLeavesTheOldFile(_WorkingFaults):
    """AC2. A list write interrupted between writing the temporary file and renaming it leaves the list file
    byte-identical to before (sha256 equal) and parseable. The fault sits on the rename itself, after the temporary
    file is written and synced: a killed writer, and a rename that fails."""

    def test_a_writer_killed_between_the_temporary_file_and_the_rename_leaves_the_file_byte_identical(self):
        before = _sha256(self.data)
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=interrupted",
                                      LIST_TEST_AT_RENAME="kill")
        self.assertEqual(code, -signal.SIGKILL, f"the writer was not killed at the rename: {out}{err}")
        self.assertEqual(_sha256(self.data), before, "the list file changed though the rename never ran")
        self.assertEqual(list_rows.read_rows(self.data), self.seeded())
        # The interruption fell AFTER the temporary file was written: the killed writer's temporary holds the change.
        left = self.leftovers()
        self.assertEqual(len(left), 1, f"expected the killed writer's one temporary file, found {left}")
        self.assertIn("interrupted", [r.get("item_text") for r in list_rows.read_rows(left[0])])

    def test_a_rename_that_fails_leaves_the_file_byte_identical(self):
        before = _sha256(self.data)
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=interrupted",
                                      LIST_TEST_AT_RENAME="fail")
        self.assertNotEqual(code, 0, f"a write whose rename failed exited 0: {out}{err}")
        self.assertNotIn("[DONE]", out)
        self.assertEqual(_sha256(self.data), before, "the list file changed though the rename failed")
        self.assertEqual(list_rows.read_rows(self.data), self.seeded())

    def test_CONTROL_the_same_write_uninterrupted_changes_the_file(self):
        before = _sha256(self.data)
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=landed")
        self.assertEqual(code, 0, out + err)
        self.assertNotEqual(_sha256(self.data), before)
        self.assertEqual(self.rows()[0].get("item_text"), "landed")

    def seeded(self) -> list:
        return [{"item_id": f"r{i}", "item_text": f"seed {i}"} for i in range(1, lock_tests.SEED_ROWS + 1)]


class LockIsNotHeldAcrossTheEmit(lock_tests._Working):
    """AC14. The lock is held for the read, change and file replacement only: with the change-event emit slowed by five
    seconds, a second writer to the same list waits about as long as a file write, not as long as the emit. Control by
    mutation: with the lock held across the emit (`lock-held-across-the-emit`) the second writer's wait runs into the
    slowed emit and the class reports FAILED.

    On a working list, because a change event is sent only for a working list today (decision lists get events in a
    later step). The first writer's emit is slowed; the second writer is fully planned and asks for the lock the moment
    that emit starts, so its wait is measured from its own ask to its own hold."""

    EMIT_DELAY = 5.0
    FILE_WRITE = 1.0   # "about as long as a file write": far under the slowed emit

    def setUp(self):
        super().setUp()
        _plant_timing(self.root)
        self.log = self.root / "timing.log"
        self.marker = self.root / "emit-started.marker"

    def timed(self, **env: str) -> "lock_tests._Writers":
        return lock_tests._Writers(self.root, env=dict(_clean_env(), LIST_TEST_TIMING_LOG=str(self.log), **env))

    def notes(self, pid: int, what: str) -> list:
        if not self.log.is_file():
            return []
        out = []
        for line in self.log.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] == str(pid) and parts[1] == what:
                out.append(float(parts[2]))
        return out

    def wait_of(self, pid: int) -> tuple:
        asked, got = self.notes(pid, "asked"), self.notes(pid, "got")
        self.assertTrue(asked and got, f"process {pid} never asked for and took the lock")
        return asked[0], got[0] - asked[0]

    def test_a_second_writer_waits_a_file_write_not_the_slowed_emit(self):
        first = self.timed(LIST_TEST_EMIT_DELAY=str(self.EMIT_DELAY), LIST_TEST_EMIT_MARK=str(self.marker)).start(
            "set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=first")
        second = self.timed(LIST_TEST_ASK_AFTER=str(self.marker)).start(
            "set", WORKING_LIST, "r2", "--as", "alice", "--field", "item_text=second")
        for name, (code, out, err) in zip(("first", "second"), lock_tests._Writers.finish([first, second])):
            self.assertEqual(code, 0, f"{name}: {out}{err}")
        started, slept = self.notes(first.pid, "emit-start"), self.notes(first.pid, "emit-slept")
        self.assertEqual((len(started), len(slept)), (1, 1), "the first writer's slowed emit did not run once")
        asked, waited = self.wait_of(second.pid)
        self.assertTrue(started[0] <= asked <= slept[0],
                        "the second writer did not ask for the lock while the first writer's emit was running; "
                        "the measurement proves nothing")
        self.assertLess(waited, self.FILE_WRITE,
                        f"the second writer waited {waited:.2f}s for the lock while the first writer's emit, slowed "
                        f"by {self.EMIT_DELAY:g}s, ran: the lock is held across the emit")
        texts = {r["item_id"]: r.get("item_text") for r in self.rows()}
        self.assertEqual((texts["r1"], texts["r2"]), ("first", "second"))

    def test_CONTROL_a_second_writer_does_wait_while_the_lock_is_held(self):
        """The measurement sees a real wait: the lock held for two seconds after the writer asks is a wait of about
        two seconds."""
        with lock_tests.holding_the_lock(self.root):
            second = self.timed(LIST_TEST_ASK_AFTER=str(self.marker)).start(
                "set", WORKING_LIST, "r2", "--as", "alice", "--field", "item_text=second")
            self.marker.write_text("go", encoding="utf-8")
            deadline = time.monotonic() + 120
            while not self.notes(second.pid, "asked") and second.poll() is None and time.monotonic() < deadline:
                time.sleep(0.02)
            time.sleep(2.0)
        code, out, err = lock_tests._Writers.finish([second])[0]
        self.assertEqual(code, 0, out + err)
        _asked, waited = self.wait_of(second.pid)
        self.assertGreaterEqual(waited, 1.5, f"a writer behind a held lock measured a wait of {waited:.2f}s")


class ContentionFailsLoudly(lock_tests.BoundedWait):
    """AC15. A writer that cannot take the lock within its bounded wait writes nothing, exits non-zero and prints an
    error that names the list; it never prints done.

    Reused: BoundedWait (f01526afb440), every gesture against a held lock: non-zero, no [DONE], an ERROR, the file
    unchanged, no change event; and its control, a lock freed inside the bound is taken. Written here: the evidence
    sentence's sha256 and no done line on stdout, and the error naming the list."""

    def test_the_error_names_the_list_and_the_file_hash_is_unchanged(self):
        before = _sha256(self.data)
        with lock_tests.holding_the_lock(self.root):
            code, out, err = self.writers.run("add", WORKING_LIST, "--as", "alice", "--text", "refused",
                                              timeout=self.BOUND)
        self.assertNotEqual(code, 0, out + err)
        self.assertEqual(_sha256(self.data), before, "the list file changed though the lock was never taken")
        self.assertEqual([line for line in out.splitlines() if "done" in line.lower()], [],
                         f"stdout carries a done line: {out}")
        errors = [line for line in err.splitlines() if line.startswith("ERROR")]
        self.assertTrue(errors, f"no error was printed: {err}")
        self.assertTrue(any(WORKING_LIST in line for line in errors), f"the error does not name the list: {errors}")


class EventFollowsTheRename(lock_tests.EventsMatchFile):
    """AC16. A change event is emitted only after the list file has been replaced, and a writer killed between the
    replacement and the emit leaves a row whose lost event the existing re-send gesture (`set` with no field) sends.
    Control by mutation: with the emit placed before the rename (`emit-before-the-rename`), an injected rename failure
    leaves an event for a row the file does not hold and the class reports FAILED.

    On a working list, because a change event is sent only for a working list today (decision lists get events in a
    later step). Reused: EventsMatchFile (f01526afb440), the journal and the file agree under concurrent writers, a write
    refused at the lock sends no event, one landed write sends one matching event."""

    def setUp(self):
        super().setUp()
        _plant_list_rows_faults(self.root)

    def gesture(self, *argv: str, **env: str) -> tuple:
        return lock_tests._Writers(self.root, env=dict(_clean_env(), **env)).run(*argv)

    def test_a_rename_that_fails_sends_no_event(self):
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=never landed",
                                      LIST_TEST_AT_RENAME="fail")
        self.assertNotEqual(code, 0, f"a write whose rename failed exited 0: {out}{err}")
        self.assertEqual(self.rows()[0].get("item_text"), "seed 1", "the file holds a change whose rename failed")
        self.assertEqual(self.studio.row_events(), [],
                         "a change event went out for a row the file does not hold")

    def test_a_writer_killed_between_the_replace_and_the_emit_leaves_a_row_the_resend_sends(self):
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=orphaned",
                                      LIST_TEST_AFTER_RENAME="kill")
        self.assertEqual(code, -signal.SIGKILL, f"the writer was not killed after the replace: {out}{err}")
        row = {r["item_id"]: r for r in self.rows()}["r1"]
        self.assertEqual(row.get("item_text"), "orphaned", "the replace did not land before the kill")
        change_id = row.get("item_change_id")
        self.assertTrue(change_id, "the landed row carries no change id to re-send")
        self.assertEqual(self.studio.row_events(), [], "an event went out though the writer died before the emit")
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"re-sent change {change_id} as ", out)
        events = self.studio.row_events()
        self.assertEqual([(e["data"]["row"], e["data"]["change_id"]) for e in events], [("r1", change_id)],
                         "the re-send did not send exactly the lost event")
        self.assert_journal_matches_file(1)


class StaleTempFileIsHarmless(_WorkingFaults):
    """AC17. The temporary file a list write uses never matches the list data pattern vault/lists/*.jsonl, and a
    temporary file left by a killed writer neither stops nor corrupts the next write: it is not read as a list, and
    every list reader's row count is unchanged by it. The leftover is made by a real writer killed between its
    temporary file and its rename."""

    PATTERN = "vault/lists/*.jsonl"

    def leave_a_leftover(self) -> Path:
        code, out, err = self.gesture("set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=killed writer",
                                      LIST_TEST_AT_RENAME="kill")
        self.assertEqual(code, -signal.SIGKILL, f"the writer was not killed at the rename: {out}{err}")
        left = self.leftovers()
        self.assertEqual(len(left), 1, f"expected the killed writer's one temporary file, found {left}")
        return left[0]

    def counts(self) -> dict:
        """What every list reader counts: the lists the wrapper scan finds, the rows the index's row reader takes for
        this list, the rows `show` prints (text and JSON), and the rows the data file's reader returns."""
        def safely(read):
            try:
                return read()
            except Exception as exc:  # noqa: BLE001 - a reader that breaks is a count that differs
                return f"{type(exc).__name__}: {exc}"

        def show_text():
            done = self.studio.tl("show", WORKING_LIST)
            match = re.search(r" — (\d+) row\(s\)", done.stdout)
            return int(match.group(1)) if done.returncode == 0 and match else f"show failed: {done.stdout}{done.stderr}"

        def show_json():
            done = self.studio.tl("show", WORKING_LIST, "--json")
            return len(json.loads(done.stdout)["rows"]) if done.returncode == 0 else f"show failed: {done.stderr}"

        return {"lists": safely(lambda: sorted(uid for uid, _o, _d in list_rows.iter_list_wrappers(self.root))),
                "index rows": safely(lambda: len(list_rows.list_row_tuples(self.root, WORKING_LIST))),
                "show": safely(show_text), "show --json": safely(show_json),
                "read_rows": safely(lambda: len(list_rows.read_rows(self.data)))}

    def test_the_temporary_file_never_matches_the_list_data_pattern(self):
        leftover = self.leave_a_leftover()
        relative = leftover.relative_to(self.root).as_posix()
        self.assertFalse(fnmatch.fnmatch(relative, self.PATTERN), f"{relative} matches {self.PATTERN}")
        self.assertEqual(sorted(self.root.glob(self.PATTERN)), [self.data],
                         f"{self.PATTERN} finds more than the list's own data file")

    def test_a_leftover_temporary_file_does_not_stop_the_next_write(self):
        leftover = self.leave_a_leftover()
        kept = leftover.read_bytes()
        code, out, err = self.gesture("add", WORKING_LIST, "--as", "alice", "--text", "after the leftover")
        self.assertEqual(code, 0, f"the leftover stopped the next write: {out}{err}")
        self.assertIn("[DONE] added", out)
        texts = [r.get("item_text") for r in self.rows()]
        self.assertEqual(len(texts), lock_tests.SEED_ROWS + 1)
        self.assertIn("after the leftover", texts)
        self.assertEqual(texts[0], "seed 1", "the killed writer's change reached the file")
        self.assertEqual(leftover.read_bytes(), kept, "the next write read or changed the leftover")

    def test_every_list_reader_counts_the_same_rows_with_a_leftover_beside_the_file(self):
        before = self.counts()
        self.assertEqual(before["read_rows"], lock_tests.SEED_ROWS, before)
        self.leave_a_leftover()
        self.assertEqual(self.counts(), before, "a leftover temporary file changed what a list reader counts")
        code, out, err = self.gesture("add", WORKING_LIST, "--as", "alice", "--text", "after the leftover")
        self.assertEqual(code, 0, out + err)
        after = {key: (value + 1 if isinstance(value, int) else value) for key, value in before.items()}
        self.assertEqual(self.counts(), after, "the write after a leftover did not leave exactly one more row")

    def test_CONTROL_a_write_with_no_leftover_lands_and_leaves_nothing_beside_the_file(self):
        code, out, err = self.gesture("add", WORKING_LIST, "--as", "alice", "--text", "plain")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.rows()), lock_tests.SEED_ROWS + 1)
        self.assertEqual(self.leftovers(), [])


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# Step 3: propose (with --replaces), the owner message, checked and its receipt, the mounted worksheet
# (AC5, AC6, AC9, AC10, AC18's propose and checked half, AC22's proposal half). Added at the end of the
# module: another builder adds classes to this file on another branch.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

# `lib` spans more than one folder, so a submodule first imported after a scratch Studio's tool put that Studio's own
# tools folder on sys.path (the whole-source rule loads the Studio's indexer) is imported from that Studio, and is gone
# once the Studio is. Import the modules step 3 reaches from THIS tree, once, before any Studio exists.
for _module_name in ("lib.orient_usage", "lib.project_check", "lib.import_pair", "lib.source_disclosure",
                     "lib.original_access", "lib.work_graph", "lib.viewer_projection", "lib.origin_ids"):
    importlib.import_module(_module_name)

RECEIPT_TYPE = "tropo.project.decisions_checked"
RECEIPT_KEYS =("project", "source", "source_sha256", "list", "accepted_rows", "proposals", "notified")
EVIDENCE_KEYS = {"source", "first_line", "last_line", "lines_sha256", "source_sha256"}
UNSAFE_WORDS = "cannot be shown safely to everyone who would read it"
CLOSURE = ("# Closure notice\n\nThe Old Mill is closed for repairs in March.\nThe workshop moves to the Town Hall.\n"
           "Parking is behind the hall.\n")
PARKING = "# Parking\n\nThe Old Mill car park is free on Saturdays.\n"
SECRET = "the landlord owes eleven thousand pounds"   # a planted protected fact


class _Step3(_Case):
    """A project with three decisions (venue owned by the researcher agent, attendance by a person, lunch by the
    agent) and sources filed into it by the Studio's own `bring`."""

    INSIDE, OUTSIDE, SCRIBE = "aaaa0000a0a1", "aaaa0000b0b1", "aaaa0000a0a2"

    def three(self, project: str = PROJECT, venue_owner: str = ACTOR) -> str:
        self.record(project, "The workshop is held at the Old Mill", owner=venue_owner)
        self.record(project, "Attendance is capped at forty", owner="mara")
        self.record(project, "Lunch is a cold buffet", owner=ACTOR)
        return str(self.named(project))

    def file(self, name: str, body: str, project: str = PROJECT) -> str:
        """File a Markdown source into the project through `bring --named`; its uid."""
        source = self.root / "notes" / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(body, encoding="utf-8")
        self.ok(self.s.project("bring", project, "--named", f"notes/{name}"))
        folder = {PROJECT: "spring workshop", SIBLING: "summer festival"}[project]
        companion = self.root / "projects" / folder / "01-inbox" / ".tropo-studio" / f"{name}.tropo.md"
        return str(_front(companion)["uid"])

    def entry(self, uid: str) -> dict:
        from lib import governed_path
        return _front(governed_path.resolve_governed_path(uid, self.root))

    def kept_receipts(self, uid: str) -> list:
        """The source-scoped receipts kept on the source's COMPANION, never on its record."""
        from lib import project_check
        return project_check.receipt_history(_front(self.root / self.entry(uid)["source_sidecar"]))

    def pair_state(self, uid: str):
        record = self.entry(uid)
        companion = _front(self.root / record["source_sidecar"])
        return companion.get("decision_check"), record.get("decision_check")

    def fingerprint(self, uid: str) -> str:
        return _sha(self.root / self.entry(uid)["original_path"])

    def propose_args(self, source: str, replaces: str = "r1", first: int = 3, last: int = 4,
                     text: str = "The workshop is held at the Town Hall", why: str = "The Old Mill is closed") -> list:
        return ["decisions", PROJECT, "propose", "--replaces", replaces, "--text", text, "--source", source,
                "--first-line", str(first), "--last-line", str(last), "--why", why]

    def propose(self, source: str, **kw) -> subprocess.CompletedProcess:
        return self.s.project(*self.propose_args(source, **kw))

    def propose_new(self, source: str, first: int = 4, last: int = 4, owner: str | None = None,
                    text: str = "The workshop is held at the Town Hall", why: str = "The notes record it",
                    project: str = PROJECT) -> subprocess.CompletedProcess:
        """Increment 2 (AC19): a proposal that replaces nothing."""
        return self.s.project("decisions", project, "propose", *(["--owner", owner] if owner else []),
                              "--text", text, "--source", source, "--first-line", str(first), "--last-line",
                              str(last), "--why", why)

    def last_json(self, proc) -> dict:
        try:
            return json.loads(proc.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            self.fail(f"no JSON outcome was printed:\n{proc.stdout}\n{proc.stderr}")

    def events(self, kind: str | None = None) -> list:
        found = []
        for stream in sorted((self.root / "vault" / "events").rglob("*.jsonl")):
            for line in stream.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    event = json.loads(line)
                    if kind is None or event.get("type") == kind:
                        found.append(event)
        return found

    def bus_text(self) -> str:
        return "".join(p.read_text(encoding="utf-8") for p in sorted((self.root / "vault" / "events").rglob("*.jsonl")))

    def messages(self) -> list:
        return [e for e in self.events("tropo.message.sent") if (e.get("data") or {}).get("kind") == "decision-proposal"]

    def written(self) -> tuple:
        """Everything a proposal or receipt may write: records, lists, project folders, the bus."""
        return (_snapshot(self.root / "vault" / "files"), _snapshot(self.root / "vault" / "lists"),
                _snapshot(self.root / "projects"), self.bus_text())

    def checked(self, project: str, *pairs, actor: str | None = ACTOR) -> subprocess.CompletedProcess:
        args = ["decisions", project, "checked"]
        for uid, fingerprint in pairs:
            args += ["--source", uid, "--fingerprint", fingerprint]
        return self.s.project(*args, actor=actor)

    def reader_cite(self, source: str, first: int, last: int) -> dict:
        proc = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-evidence.py"), "--as", ACTOR_UID, "cite",
                               source, str(first), str(last), "--json"], cwd=self.root, capture_output=True, text=True,
                              env=self.s.env(), timeout=300)
        return json.loads(proc.stdout)

    # -- the restricted Studio: a private group holding INSIDE and the agent SCRIBE; OUTSIDE and the researcher are
    #    not in it. The projection is the production class given that resolver, as RecordAndShow's access cases do.
    def restricted(self) -> None:
        for uid, title in ((self.INSIDE, "Inside principal"), (self.OUTSIDE, "Outside principal")):
            (self.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: '{uid}'\ntype: principal\ntitle: {title}\nowner: {ACTOR}\nprincipal_class: human\n"
                f"status: active\nstate: active\nextraction_scope: ship\nschema_version: 2\n---\n\nPrincipal.\n",
                encoding="utf-8")
        (self.root / "agents" / "scribe").mkdir(parents=True, exist_ok=True)
        (self.root / "vault" / "agents" / f"{self.SCRIBE}.md").write_text(
            f'---\nuid: "{self.SCRIBE}"\ntype: agent\nagent: scribe\nstatus: active\n---\n', encoding="utf-8")
        self.s.freshen([self.INSIDE, self.OUTSIDE])

    #: Who the private group holds. `everyone()` widens it to every identity the Studio lists, so a private source is
    #: then visible to every known reader of the shared log and hidden only from an unlisted one (Argus A225,
    #: step3-restricted-sources.md ruling 2).
    members: tuple = ()

    def everyone(self) -> None:
        self.members = (self.INSIDE, self.OUTSIDE, self.SCRIBE, ACTOR_UID)

    def projection(self):
        from lib.viewer_projection import SourceGraphSource, ViewerProjection
        from tests.test_viewer_projection import _group, _principal, build_resolver
        members = list(self.members or (self.INSIDE, self.SCRIBE))
        resolver, _ = build_resolver([_group("deadbeef", "private", members=members)],
                                     [_principal(u) for u in (self.INSIDE, self.OUTSIDE, self.SCRIBE, ACTOR_UID)])
        return ViewerProjection(SourceGraphSource(self.root), resolver=resolver,
                                legacy_segment_aliases={"private": "deadbeef"})

    def main(self, caller: str, *args, project: str = PROJECT) -> tuple:
        """tropo-project.py's own main in this process, under the restricted projection: (exit, stdout, stderr)."""
        from lib.project_inbox import _tool
        from lib.viewer_projection import ViewerProjection
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()
        built = self.projection()
        with mock.patch.object(ViewerProjection, "from_repo_root", side_effect=lambda *a, **k: built), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = tool.main(["--studio", str(self.root), "--as", caller, "decisions", project, *args])
            except SystemExit as exc:   # a verb the parser does not know: an exit code, so a red is by assertion
                code = exc.code if isinstance(exc.code, int) else 2
        return code, out.getvalue(), err.getvalue()

    def scope(self, uid: str, scope: str) -> None:
        """Set a record's audience; for a filed source, on both files of its pair."""
        from lib import governed_path
        path = governed_path.resolve_governed_path(uid, self.root)
        paths = [path]
        sidecar = _front(path).get("source_sidecar")
        if sidecar:
            paths.append(self.root / sidecar)
        for target in paths:
            text = target.read_text(encoding="utf-8")
            text, n = re.subn(r"^extraction_scope:.*$", f"extraction_scope: {scope}", text, count=1, flags=re.M)
            if not n:
                end = text.index("\n---", 3)
                text = text[:end] + f"\nextraction_scope: {scope}" + text[end:]
            target.write_text(text, encoding="utf-8")
        self.s.freshen([uid])

    def set_owner(self, row_id: str, owner: str) -> None:
        listed = str(self.named(PROJECT))
        rows = self.s.rows(listed)
        for row in rows:
            if row["item_id"] == row_id:
                row["item_owner"] = owner
        list_rows.write_rows(self.s.data_path(listed), rows)

    def persons(self) -> None:
        """No agent anywhere on the ladder: r1 and the project are owned by a person, so no message is sent."""
        self.set_owner("r1", "mara")
        self.s.set_field(PROJECT, "owner", "mara")
        self.s.freshen([PROJECT])

    def audiences(self, project: str, listed: str, source: str | None = None, src: str | None = None) -> None:
        self.scope(PROJECT, project)
        self.scope(str(self.named(PROJECT)), listed)
        if source and src:
            self.scope(source, src)
            # A filed source names its inbox folder in member_of, and the whole-source rule declines a source that
            # references a record its reader may not see: the folder takes the source's audience too.
            for parent in _members(self.entry(source).get("member_of")):
                if parent not in (PROJECT, SIBLING):
                    self.scope(parent, src)

    def plain(self, uid: str, scope: str, *, body: str = "A memo.\n") -> str:
        """A governed record that is no filed source: what a source may reference."""
        (self.root / "vault" / "files" / f"{uid}.md").write_text(
            f"---\nuid: '{uid}'\ntype: document\ntitle: \"Memo\"\nowner: {ACTOR}\nstatus: active\n"
            f"state: active\nextraction_scope: {scope}\nschema_version: 2\n---\n\n{body}", encoding="utf-8")
        self.s.freshen([uid])
        return uid

    def document(self, name: str, scope: str, *, refs: str = "", body: str = CLOSURE) -> str:
        """A Markdown source filed into PROJECT by `bring` (a proposal may cite only a source filed in its project),
        given `scope` with its inbox folder. `refs`, when given, is a front-matter line of the original, so the source
        references another record. Returns the source's uid."""
        text = (f"---\n{refs}---\n\n" if refs else "") + body
        uid = self.file(f"{name}.md", text)
        self.scope(uid, scope)
        for parent in _members(self.entry(uid).get("member_of")):
            if parent not in (PROJECT, SIBLING):
                self.scope(parent, scope)
        return uid


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC5
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class ProposeWritesOnePointerRow(_Step3):
    """AC5: one proposed row whose item_relates_to names the accepted row of the named project's own list, whose
    owner is that row's, and whose item_evidence is the five-key object a reader recomputes; the accepted row is
    byte-identical. Before any effect, every reader of the project or its list and every recipient may see the whole
    source; else one neutral refusal and nothing written."""

    def test_one_proposed_row_pointing_at_the_accepted_row_with_the_readers_own_hashes(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        before = [dict(r) for r in self.s.rows(listed)]
        outcome = self.last_json(self.ok(self.propose(uid)))
        rows = self.s.rows(listed)
        self.assertEqual(len(rows), 4, "propose did not write exactly one row")
        row = rows[-1]
        self.assertEqual(outcome.get("row"), row["item_id"])
        self.assertEqual(row.get("item_status"), "proposed")
        self.assertEqual(row.get("item_relates_to"), "r1")
        self.assertEqual(row.get("item_owner"), before[0]["item_owner"])
        self.assertEqual(row.get("item_added_by"), ACTOR)
        evidence = row.get("item_evidence")
        self.assertIsInstance(evidence, dict, "item_evidence is not an object")
        self.assertEqual(set(evidence), EVIDENCE_KEYS)
        cited = self.reader_cite(uid, 3, 4)
        self.assertEqual((evidence["first_line"], evidence["last_line"]), (3, 4))
        self.assertEqual(evidence["lines_sha256"], cited["slice_sha256"])
        self.assertEqual(evidence["source_sha256"], cited["source_hash"])
        self.assertEqual(rows[:3], before, "an accepted row changed")

    def test_CONTROL_a_changed_source_byte_changes_the_recomputed_hash(self):
        self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.propose(uid))
        evidence = self.s.rows(str(self.named(PROJECT)))[-1]["item_evidence"]
        original = self.root / self.entry(uid)["original_path"]
        original.write_bytes(original.read_bytes().replace(b"Town Hall", b"Town Hell"))
        self.assertNotEqual(self.reader_cite(uid, 3, 4)["source_hash"], evidence["source_sha256"])

    def test_a_string_evidence_is_reported_as_malformed_by_the_reader_of_the_row(self):
        listed = self.three()
        self.plant(listed, self.s.rows(listed) + [
            {"item_id": "r4", "item_text": "Venue is the barn", "item_owner": ACTOR, "item_status": "proposed",
             "item_relates_to": "r1", "item_evidence": "notes/closure.md lines 3-4", "item_why": "typed by hand"}])
        row = {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}["r4"]
        self.assertTrue(row.get("item_evidence_malformed"), f"a string evidence was not reported: {row}")
        out = self.ok(self.s.project("decisions", PROJECT, "show")).stdout
        self.assertIn("item_evidence: malformed", out)

    def test_refusals_write_nothing(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.propose(uid))
        before = self.written()
        cases = {"a row that is not accepted": dict(replaces="r4"), "a row that does not exist": dict(replaces="r9"),
                 "a span the reader cannot cite": dict(source=uid, first=3, last=99)}
        for label, kw in cases.items():
            source = kw.pop("source", uid)
            proc = self.propose(source, **kw)
            self.assertNotEqual(proc.returncode, 0, f"{label} was proposed:\n{proc.stdout}")
            self.assertIn("Nothing was written", proc.stderr, label)
        proc = self.s.project("decisions", PROJECT, "propose", "--text", "x", "--source", uid, "--first-line", "1",
                              "--last-line", "6", "--why", "y")
        self.assertNotEqual(proc.returncode, 0, "a new decision citing six lines was filed (AC19 allows five)")
        proc = self.s.project("decisions", PROJECT, "propose", "--replaces", "r1", "--owner", "mara", "--text", "x",
                              "--source", uid, "--first-line", "3", "--last-line", "4", "--why", "y")
        self.assertNotEqual(proc.returncode, 0, "--owner with --replaces was taken (the replaced row owns a change)")
        self.assertEqual(self.written(), before, "a refused proposal wrote something")
        self.assertEqual(len(self.s.rows(listed)), 4)

    def test_a_replaces_that_is_no_row_id_says_it_takes_the_row_id_the_worksheet_prints(self):
        """Argus A226 (proposal-after-checked-ruling.md): the list's uid in --replaces is refused, and the refusal gives
        the next valid action."""
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        before = self.written()
        proc = self.propose(uid, replaces=listed)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("Nothing was written", proc.stderr)
        self.assertIn("--replaces takes the row ID the worksheet prints", proc.stderr)
        self.assertEqual(self.written(), before, "a refused proposal wrote something")

    def test_a_visible_source_that_references_a_hidden_record_is_refused_neutrally(self):
        self.three()
        self.restricted()
        self.plain("aaaa0000c0c2", "private", body="Private memo.\n")
        source = self.document("aaaa0000c0c1", "ship", refs="refs: ['aaaa0000c0c2']\n")
        self.persons()
        self.audiences("ship", "ship")
        before = self.written()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source, text=f"Move: {SECRET}", why=SECRET)[2:])
        self.assertNotEqual(code, 0, out)
        self.assertIn(UNSAFE_WORDS, err)
        for leak in (SECRET, "aaaa0000c0c2", self.OUTSIDE, "Outside"):
            self.assertNotIn(leak, out + err, f"the refusal disclosed {leak!r}")
        self.assertEqual(self.written(), before, "a refused proposal wrote something")

    def test_one_reader_of_the_list_excluded_from_the_source_is_refused(self):
        self.three()
        self.restricted()
        self.persons()
        source = self.document("aaaa0000c0c3", "private")
        # The segment rule passes (project and source share the audience), but the list is read by everyone.
        self.audiences("private", "ship")
        before = self.written()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source, text=f"Move: {SECRET}", why=SECRET)[2:])
        self.assertNotEqual(code, 0, out)
        self.assertIn(UNSAFE_WORDS, err)
        self.assertNotIn(SECRET, out + err)
        self.assertEqual(self.written(), before, "a refused proposal wrote something")

    def test_an_audience_that_cannot_be_resolved_is_refused(self):
        self.three()
        source = self.document("aaaa0000c0c4", "ship")
        self.persons()
        pd = self.pd()
        self.needs(pd, "propose", "_Audience")
        before = self.written()

        def unresolved(*_a, **_k):
            raise RuntimeError("group registry unreadable")
        with mock.patch.object(pd._Audience, "readers", unresolved):
            with self.assertRaises(pd.DecisionListError) as caught:
                pd.propose(self.root, PROJECT, replaces="r1", text="Move", source=source, first_line=3, last_line=4,
                           why="closed", actor=ACTOR, viewer=ACTOR_UID)
        self.assertIn(UNSAFE_WORDS, str(caught.exception))
        self.assertNotIn("registry", str(caught.exception))
        self.assertEqual(self.written(), before)

    def test_CONTROL_the_same_source_with_every_reader_permitted_is_proposed(self):
        self.three()
        self.restricted()
        self.plain("aaaa0000c0c2", "ship", body="Public memo.\n")
        source = self.document("aaaa0000c0c1", "ship", refs="refs: ['aaaa0000c0c2']\n")
        self.persons()
        self.audiences("ship", "ship")
        code, out, err = self.main(self.INSIDE, *self.propose_args(source, text=f"Move: {SECRET}", why=SECRET)[2:])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.s.rows(str(self.named(PROJECT)))[-1]["item_status"], "proposed")
        self.assertNotIn(SECRET, self.bus_text(), "the proposed text or reason reached the event log")

    def test_CONTROL_a_private_source_in_a_private_project_and_list_is_proposed(self):
        self.three()
        self.restricted()
        self.persons()
        source = self.document("aaaa0000c0c3", "private")
        self.audiences("private", "private")
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.last_json(subprocess.CompletedProcess([], 0, out, ""))["notified"], "undelivered")


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC6
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class RepeatNamesTheExistingProposal(_Step3):
    """AC6: proposing again from the same source against the same accepted row writes nothing, exits 0 and names the
    existing proposal; a different source against the same row writes a second proposal."""

    def test_a_repeat_writes_nothing_and_names_the_existing_row(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        first = self.last_json(self.ok(self.propose(uid)))
        before = self.written()
        proc = self.ok(self.propose(uid, first=3, last=3, text="Venue: Town Hall"))
        again = self.last_json(proc)
        self.assertEqual(again.get("outcome"), "already proposed")
        self.assertEqual(again.get("row"), first["row"])
        self.assertIn(first["row"], proc.stdout)
        self.assertEqual(self.written(), before, "a repeat wrote something")
        self.assertEqual(len(self.s.rows(listed)), 4)
        self.assertEqual(len(self.messages()), 1, "a repeat sent a second message")

    def test_CONTROL_a_different_source_against_the_same_row_writes_a_second_proposal(self):
        listed = self.three()
        one = self.file("closure.md", CLOSURE)
        two = self.file("update.md", CLOSURE.replace("Closure notice", "Venue update"))
        self.ok(self.propose(one))
        second = self.last_json(self.ok(self.propose(two)))
        self.assertEqual(second.get("outcome"), "proposed")
        self.assertEqual([r["item_status"] for r in self.s.rows(listed)].count("proposed"), 2)

    def test_increment_2_a_new_decision_from_an_overlapping_span_of_the_same_source_is_a_repeat(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        first = self.last_json(self.ok(self.propose_new(uid, first=3, last=4)))
        before = self.written()
        proc = self.ok(self.propose_new(uid, first=4, last=5, text="Venue: Town Hall"))
        again = self.last_json(proc)
        self.assertEqual((again.get("outcome"), again.get("row")), ("already proposed", first["row"]), proc.stdout)
        self.assertIn(first["row"], proc.stdout)
        self.assertEqual(self.written(), before, "a repeat of a new decision wrote something")
        self.assertEqual(len(self.s.rows(listed)), 4)

    def test_increment_2_CONTROL_two_different_spans_of_one_source_are_two_proposals(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.propose_new(uid, first=3, last=3, text="The Old Mill is not used in March"))
        second = self.last_json(self.ok(self.propose_new(uid, first=5, last=5, text="Parking is behind the hall")))
        self.assertEqual(second.get("outcome"), "proposed", second)
        self.assertEqual([r["item_status"] for r in self.s.rows(listed)].count("proposed"), 2)

    def test_increment_2_CONTROL_a_change_from_the_same_span_is_not_a_repeat_of_a_new_decision(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.propose_new(uid, first=3, last=4))
        second = self.last_json(self.ok(self.propose(uid, first=3, last=4)))
        self.assertEqual(second.get("outcome"), "proposed", second)
        self.assertEqual([r["item_status"] for r in self.s.rows(listed)].count("proposed"), 2)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC10
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class OwnerMessageAndKeeperFallback(_Step3):
    """AC10: at most one message with a reply required, carrying project, list, row, relates_to and source: to the
    decision's owner when an agent of this Studio, else the project's owner when one, else none (undelivered). Every
    actual recipient is checked under AC5's rule; an owner label adds no recipient; the shared log gets only what its
    readers may know."""

    def _one_message(self, listed: str, row: str, source: str) -> dict:
        sent = self.messages()
        self.assertEqual(len(sent), 1, f"{len(sent)} owner messages were sent")
        data = sent[0]["data"]
        self.assertTrue(data.get("reply_required"))
        for key, value in (("project", PROJECT), ("list", listed), ("row", row), ("relates_to", "r1"),
                           ("source", source)):
            self.assertEqual(data.get(key), value, key)
        return sent[0]

    def test_an_agent_owner_gets_one_message(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        outcome = self.last_json(self.ok(self.propose(uid)))
        self.assertEqual(outcome.get("notified"), "owner")
        message = self._one_message(listed, outcome["row"], uid)
        self.assertEqual(message.get("subject"), ACTOR_UID, "the message was not addressed to the owner agent")
        for words in ("Town Hall", "Old Mill is closed"):
            self.assertNotIn(words, json.dumps(message), "the message quoted the proposal or the source")

    def test_a_person_owner_under_an_agent_owned_project_falls_back_to_the_project_owner(self):
        listed = self.three(venue_owner="mara")
        uid = self.file("closure.md", CLOSURE)
        outcome = self.last_json(self.ok(self.propose(uid)))
        self.assertEqual(outcome.get("notified"), "project-owner")
        self.assertEqual(self.s.rows(listed)[-1].get("item_owner"), "mara",
                         "the proposal's owner is not the decision's owner (the proposer here is the researcher)")
        message = self._one_message(listed, outcome["row"], uid)
        self.assertEqual(message.get("subject"), ACTOR_UID)

    def test_a_person_owner_under_a_person_owned_project_gets_no_message_and_says_undelivered(self):
        self.three(venue_owner="mara")
        uid = self.file("closure.md", CLOSURE)
        self.s.set_field(PROJECT, "owner", "mara")
        self.s.freshen([PROJECT])
        proc = self.ok(self.propose(uid))
        self.assertEqual(self.last_json(proc).get("notified"), "undelivered")
        self.assertIn("tell the owner in person", proc.stdout)
        self.assertEqual(self.messages(), [], "a message was sent with no addressable owner")
        receipt = self.last_json(self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid)))))
        self.assertEqual(receipt["sources"][0]["receipt"]["notified"], "undelivered")

    def test_a_known_owner_denied_the_source_is_refused_with_nothing_written(self):
        self.three()                       # r1's owner is the researcher agent, outside the private group
        self.restricted()
        source = self.document("aaaa0000c0c3", "private")
        self.audiences("private", "private")
        before = self.written()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertNotEqual(code, 0, out)
        self.assertIn(UNSAFE_WORDS, err)
        self.assertEqual(self.written(), before, "a refused proposal wrote something")

    def test_CONTROL_a_person_name_owner_is_proposed_undelivered_and_adds_no_viewer(self):
        self.three()
        self.restricted()
        source = self.document("aaaa0000c0c3", "private")
        self.audiences("private", "private")
        self.persons()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out.strip().splitlines()[-1]).get("notified"), "undelivered")
        self.assertEqual(self.messages(), [])

    def test_the_shared_log_never_carries_a_restricted_source(self):
        """The owner (the agent scribe) may see everything, but the log's other readers may not: refused before any
        effect, and no event names the source."""
        self.three(venue_owner="scribe")
        self.restricted()
        source = self.document("aaaa0000c0c3", "private")
        self.audiences("private", "private")
        before = self.written()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertNotEqual(code, 0, out)
        self.assertIn(UNSAFE_WORDS, err)
        self.assertNotIn(source, self.bus_text(), "the restricted source's uid reached the shared log")
        self.assertEqual(self.written(), before)

    def test_CONTROL_a_source_every_log_reader_may_see_is_sent_to_the_agent_owner(self):
        self.three(venue_owner="scribe")
        self.restricted()
        source = self.document("aaaa0000c0c3", "ship")
        self.audiences("ship", "ship")
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertEqual(code, 0, err)
        sent = self.messages()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].get("subject"), self.SCRIBE)
        self.assertEqual(sent[0]["data"].get("source"), source)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC9 (and the check-at-filing spec's AC4 and AC7, which this receipt closes)
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class CheckedReceiptEvenAtZero(_Step3):
    """AC9 as amended: a durable receipt for the content version the worksheet laid out, even with no proposal. The
    ordinary event when the log's readers may know every field; else the source-scoped receipt on the pair and no
    identifying event; a stale fingerprint writes nothing; a retry is idempotent; a failed persistence leaves the
    check open; several sources, one receipt each."""

    def test_a_permitted_zero_proposal_check_writes_the_ordinary_receipt(self):
        listed = self.three()
        uid = self.file("parking.md", PARKING)
        self.assertEqual(self.pair_state(uid), ("unchecked", "unchecked"))
        fingerprint = self.fingerprint(uid)
        self.ok(self.checked(PROJECT, (uid, fingerprint)))
        receipts = self.events(RECEIPT_TYPE)
        self.assertEqual(len(receipts), 1)
        data = receipts[0]["data"]
        self.assertEqual({k: data.get(k) for k in RECEIPT_KEYS},
                         {"project": PROJECT, "source": uid, "source_sha256": fingerprint, "list": listed,
                          "accepted_rows": ["r1", "r2", "r3"], "proposals": [], "notified": None})
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))

    def test_a_receipt_with_a_proposal_names_it_and_the_case(self):
        self.three()
        uid = self.file("closure.md", CLOSURE)
        row = self.last_json(self.ok(self.propose(uid)))["row"]
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        data = self.events(RECEIPT_TYPE)[0]["data"]
        self.assertEqual((data["proposals"], data["notified"]), ([row], "owner"))

    def test_a_retry_is_idempotent(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        pair = (uid, self.fingerprint(uid))
        self.ok(self.checked(PROJECT, pair))
        before = self.written()
        outcome = self.last_json(self.ok(self.checked(PROJECT, pair)))
        self.assertEqual(outcome["sources"][0]["outcome"], "already checked")
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1, "a retry wrote a second receipt")
        self.assertEqual(self.written(), before)

    # -- a proposal filed after its source's check closed (Argus A226, proposal-after-checked-ruling.md) --

    def test_a_proposal_filed_after_the_close_is_said_and_the_receipt_is_kept(self):
        """Vela's order: a propose with the list's uid in --replaces is refused; checked closes with no proposal; the
        corrected propose is written and says the receipt does not include it; checked again says the same. The one
        receipt is never rewritten, and the owner still sees the proposal."""
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        pair = (uid, self.fingerprint(uid))
        refused = self.propose(uid, replaces=listed)
        self.assertNotEqual(refused.returncode, 0, refused.stdout)
        self.ok(self.checked(PROJECT, pair))
        receipt = self.events(RECEIPT_TYPE)
        self.assertEqual(len(receipt), 1)
        self.assertEqual(receipt[0]["data"]["proposals"], [])
        proc = self.ok(self.propose(uid))
        row = self.last_json(proc)["row"]
        self.assertEqual(self.last_json(proc)["outcome"], "proposed")
        said = [line for line in proc.stdout.splitlines() if line.startswith("NOTE:")]
        self.assertEqual(len(said), 1, f"the proposal did not say the receipt leaves it out:\n{proc.stdout}")
        self.assertIn(receipt[0].get("id") or receipt[0]["event_uid"], said[0])
        self.assertIn(f"does not include proposal {row}", said[0])
        before = self.written()
        again = self.ok(self.checked(PROJECT, pair))
        item = self.last_json(again)["sources"][0]
        self.assertEqual(item["outcome"], "already checked")
        self.assertIn(f"does not include proposal {row}", item.get("receipt_note") or "")
        self.assertIn(f"NOTE: {item['receipt_note']}", again.stdout)
        self.assertEqual(self.written(), before, "checking the closed version again wrote something")
        self.assertEqual(self.events(RECEIPT_TYPE), receipt, "the receipt was rewritten or a second one was written")
        shown = {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}
        self.assertEqual(shown[row]["item_status"], "proposed", "the owner does not see the later proposal")

    def test_CONTROL_a_proposal_the_receipt_includes_is_said_nothing_more(self):
        self.three()
        uid = self.file("closure.md", CLOSURE)
        pair = (uid, self.fingerprint(uid))
        first = self.ok(self.propose(uid))
        self.assertIsNone(self.last_json(first).get("receipt_note"))
        self.ok(self.checked(PROJECT, pair))
        again = self.ok(self.checked(PROJECT, pair))
        self.assertEqual(self.last_json(again)["sources"][0]["outcome"], "already checked")
        self.assertNotIn("receipt_note", self.last_json(again)["sources"][0])
        self.assertNotIn("NOTE:", first.stdout + again.stdout)

    def test_CONTROL_a_proposal_citing_an_edited_source_names_no_earlier_receipt(self):
        """The receipt closed an earlier version; a proposal citing the version on disk now is not that check's."""
        self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        original = self.root / self.entry(uid)["original_path"]
        original.write_bytes(original.read_bytes() + b"Coffee is served at ten.\n")
        proc = self.ok(self.propose(uid))
        self.assertEqual(self.last_json(proc)["outcome"], "proposed")
        self.assertIsNone(self.last_json(proc).get("receipt_note"))
        self.assertNotIn("NOTE:", proc.stdout)

    def test_CONTROL_a_proposal_from_another_version_is_not_named_when_the_checked_one_returns(self):
        """Close A, edit to B, propose from B, put A back and check it again (Argus A227)."""
        self.three()
        uid = self.file("closure.md", CLOSURE)
        first = self.fingerprint(uid)
        self.ok(self.checked(PROJECT, (uid, first)))
        original = self.root / self.entry(uid)["original_path"]
        kept = original.read_bytes()
        original.write_bytes(kept + b"Coffee is served at ten.\n")
        self.assertEqual(self.last_json(self.ok(self.propose(uid)))["outcome"], "proposed")
        original.write_bytes(kept)
        self.assertEqual(self.fingerprint(uid), first, "premise: the checked version is back")
        proc = self.ok(self.checked(PROJECT, (uid, first)))
        self.assertEqual(self.last_json(proc)["sources"][0]["outcome"], "already checked", proc.stdout)
        self.assertNotIn("NOTE:", proc.stdout)

    def test_a_stale_fingerprint_writes_nothing_and_leaves_the_check_open(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        stale = "0" * 64
        before = self.written()
        proc = self.checked(PROJECT, (uid, stale))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.events(RECEIPT_TYPE), [], "a stale close wrote a receipt event")
        self.assertEqual(self.written(), before, "a stale close wrote something")
        self.assertEqual(self.pair_state(uid), ("unchecked", "unchecked"))

    def test_CONTROL_the_current_fingerprint_closes(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))

    def test_a_skipped_call_leaves_no_receipt(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        self.assertEqual(self.events(RECEIPT_TYPE), [])
        self.assertEqual(self.kept_receipts(uid), [])
        self.assertEqual(self.pair_state(uid), ("unchecked", "unchecked"))

    def _restricted_source(self) -> str:
        self.three()
        self.restricted()
        uid = self.file("parking.md", PARKING)
        self.audiences("ship", "ship", uid, "private")
        return uid

    def test_a_source_narrower_than_the_log_keeps_one_scoped_receipt_and_no_shared_event(self):
        uid = self._restricted_source()
        code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.events(RECEIPT_TYPE), [], "an identifying receipt event reached the shared log")
        self.assertNotIn(uid, self.bus_text(), "the restricted source's uid reached the shared log")
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))
        from lib import project_check
        built = self.projection()
        from lib.viewer_projection import ViewerProjection
        with mock.patch.object(ViewerProjection, "from_repo_root", side_effect=lambda *a, **k: built):
            kept = project_check.scoped_receipt(self.root, uid, actor=self.INSIDE)
            hidden = project_check.scoped_receipt(self.root, uid, actor=self.OUTSIDE)
        self.assertIsNotNone(kept, "an authorized reader cannot recover the scoped receipt")
        self.assertEqual((kept["source"], kept["source_sha256"], kept["proposals"]),
                         (uid, self.fingerprint(uid), []))
        self.assertIsNone(hidden, "a broader reader can read the scoped receipt")

    def test_CONTROL_the_same_check_on_a_public_source_writes_the_ordinary_event(self):
        self.three()
        self.restricted()
        uid = self.file("parking.md", PARKING)
        self.audiences("ship", "ship", uid, "ship")
        code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1)

    def test_a_failed_persistence_leaves_the_check_open_and_says_so_neutrally(self):
        uid = self._restricted_source()
        from lib import import_pair

        def broken(*_a, **_k):
            raise OSError("disk full")
        with mock.patch.object(import_pair, "patch_pair", broken):
            code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertNotEqual(code, 0, out)
        self.assertIn("its check stays open", out)
        self.assertNotIn("disk full", out + err)
        self.assertEqual(self.pair_state(uid), ("unchecked", "unchecked"))
        self.assertEqual(self.kept_receipts(uid), [])
        self.assertEqual(self.events(RECEIPT_TYPE), [])

    def test_several_sources_one_call_one_receipt_each(self):
        self.three()
        uids = [self.file(f"note{n}.md", f"# Note {n}\n\nNothing about the venue.\n") for n in range(3)]
        self.ok(self.checked(PROJECT, *[(uid, self.fingerprint(uid)) for uid in uids]))
        self.assertEqual(sorted(e["data"]["source"] for e in self.events(RECEIPT_TYPE)), sorted(uids))
        self.assertEqual([self.pair_state(uid) for uid in uids], [("checked", "checked")] * 3)

    def test_the_receipt_type_is_registered_with_its_data_keys(self):
        from lib import event_types
        self.assertTrue(event_types.is_registered(RECEIPT_TYPE))
        self.needs(event_types, "required_data_keys")
        self.assertEqual(set(event_types.required_data_keys(RECEIPT_TYPE)), set(RECEIPT_KEYS))
        complaints = event_types.check(RECEIPT_TYPE, {"work": PROJECT, "project": PROJECT, "source": "x"})
        self.assertTrue(any("source_sha256" in c for c in complaints), complaints)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC18, the propose and checked half; AC22, the proposal half
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class _PredateStep3:
    """AC18 (propose and checked half): in a project that names no list, propose refuses with the not-named sentence
    and creates nothing; an explicit checked reports it and writes its receipt with no list, rows or proposals."""

    def test_propose_refuses_with_the_same_sentence_and_creates_no_list(self):
        uid = self.file("closure.md", CLOSURE)
        self.assertIsNone(self.named(PROJECT))
        before = self.written()
        proc = self.propose(uid)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(NOT_NAMED, proc.stderr)
        self.assertEqual(self.written(), before, "propose wrote into a project that names no list")
        self.assertEqual(self.s.decision_lists_of(PROJECT), [])

    def test_checked_reports_the_missing_list_and_writes_its_receipt_without_one(self):
        uid = self.file("closure.md", CLOSURE)
        proc = self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        self.assertIn(NOT_NAMED, proc.stdout)
        receipts = self.events(RECEIPT_TYPE)
        self.assertEqual(len(receipts), 1)
        data = receipts[0]["data"]
        self.assertEqual((data["list"], data["accepted_rows"], data["proposals"], data["notified"]),
                         (None, [], [], None))
        self.assertEqual(self.s.decision_lists_of(PROJECT), [], "checked created a list")
        self.assertIsNone(self.named(PROJECT))


class ProjectsThatPredateTheList(_PredateStep3, _Step3, ProjectsThatPredateTheList):  # noqa: F811 - extended
    """AC18, both halves: the step 2 cases above, and step 3's propose and checked cases."""


class _DatesStep3:
    """AC22 (proposal half): a proposal's display, text and JSON, shows its cited source's recorded source_date and
    source_date_basis; an undated source shows unknown."""

    def _proposal(self, body: str, name: str) -> dict:
        self.three()
        uid = self.file(name, body)
        row = self.last_json(self.ok(self.propose(uid)))["row"]
        return uid, {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}[row]

    def test_a_dated_source_shows_its_date_and_basis_on_the_proposal(self):
        uid, row = self._proposal("Date: 2026-11-03\n\nThe Old Mill is closed for repairs.\nUse the Town Hall.\n",
                                  "dated.md")
        recorded = self.entry(uid)
        self.assertEqual((recorded.get("source_date"), recorded.get("source_date_basis")), ("2026-11-03", "stated"))
        self.assertEqual((row.get("source_date"), row.get("source_date_basis")), ("2026-11-03", "stated"))
        out = self.ok(self.s.project("decisions", PROJECT, "show")).stdout
        self.assertIn("source date: 2026-11-03 (basis stated)", out)

    def test_CONTROL_an_undated_source_shows_unknown(self):
        _uid, row = self._proposal(CLOSURE, "closure.md")
        self.assertEqual((row.get("source_date"), row.get("source_date_basis")), ("unknown", "unknown"))
        out = self.ok(self.s.project("decisions", PROJECT, "show")).stdout
        self.assertIn("source date: unknown (basis unknown)", out)


class DecisionDates(_DatesStep3, _Step3, DecisionDates):  # noqa: F811 - extended, as the brief asks
    """AC22: the record and show half above, and the proposal half."""


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Every command the filing lines and the worksheet print actually runs
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class PrintedCommandsRun(_Step3):
    """The brief's item 5: `decisions <project> check` is mounted, and every command the filing lines, the worksheet
    and the listing print runs as printed (placeholders filled in), as a subprocess from the Studio's root."""

    COMMAND = re.compile(r"(python3 vault/tools/\S+\.py .*?)(?:$|`)")

    def run_printed(self, command: str) -> subprocess.CompletedProcess:
        import shlex
        argv = shlex.split(command)
        self.assertEqual(argv[0], "python3")
        return subprocess.run([sys.executable, "-B", *argv[1:]], cwd=self.root, capture_output=True, text=True,
                              env=self.s.env(), timeout=600)

    def commands(self, text: str) -> list:
        return [m.group(1).strip() for line in text.splitlines() for m in [self.COMMAND.search(line)] if m]

    def test_every_printed_command_runs(self):
        self.three()
        (self.root / "notes").mkdir(exist_ok=True)
        (self.root / "notes" / "closure.md").write_text(CLOSURE, encoding="utf-8")
        filing = self.ok(self.s.project("bring", PROJECT, "--named", "notes/closure.md")).stdout
        printed = [c for c in self.commands(filing) if " decisions " in c]
        self.assertEqual(len(printed), 1, filing)
        worksheet = self.run_printed(printed[0])
        self.assertEqual(worksheet.returncode, 0, worksheet.stdout + worksheet.stderr)
        lines = self.commands(worksheet.stdout)
        def verb_of(command: str) -> str:
            if "tropo-evidence.py" in command:
                return "read"
            verb = command.split(" decisions ")[1].split()[1]
            return "new" if verb == "propose" and "--replaces" not in command else verb  # increment 2's command
        verbs = {verb_of(c): c for c in lines}
        self.assertEqual(set(verbs), {"read", "propose", "new", "checked"}, worksheet.stdout)
        for verb in ("read", "propose", "new", "checked"):
            command = (verbs[verb].replace("<row-id>", "r1").replace("<N>", "3").replace("<M>", "4")
                       .replace("[--owner <name>]", "--owner mara")
                       .replace('"<the new decision>"', '"Parking is behind the hall"')
                       .replace('"<the decision as this source would change it>"', '"Venue is the Town Hall"')
                       .replace('"<one line>"', '"The Old Mill is closed"'))
            done = self.run_printed(command)
            self.assertEqual(done.returncode, 0, f"{command}\n{done.stdout}\n{done.stderr}")
        listing = self.run_printed(f"python3 vault/tools/tropo-project.py decisions {PROJECT} check --unchecked "
                                   f"--as {ACTOR}")
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)

    def test_the_listing_and_the_record_command_printed_for_a_project_with_no_list_run(self):
        (self.root / "notes").mkdir(exist_ok=True)
        (self.root / "notes" / "a.md").write_text("# A\n\nText.\n", encoding="utf-8")
        filing = self.ok(self.s.project("bring", SIBLING, "--named", "notes/a.md")).stdout
        record = [c for c in self.commands(filing) if " record " in c]
        self.assertEqual(len(record), 1, filing)
        done = self.run_printed(record[0].replace('"<the decision>"', '"Doors at nine"').replace("<name>", "alice"))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.named(SIBLING))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Argus A225, step3-restricted-sources.md (7 December): the shared event log's readership is not proved closed by a
# census of known identities, so its check covers an unlisted reader too (the board's public-reader sentinel). The gate
# cases: the same source with the log's readers permitted and with a reader outside them; a fallback project-owner
# message; a person-named owner with no endpoint (board only). Each checks the persisted outputs and side effects.
# The private group here holds EVERY identity the Studio lists, so a private source is hidden only from the unlisted
# reader. Run inside AC10's and AC9's classes (rebound below), whose commands are the locked ones.
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class _UnlistedLogReaderMessages:
    """AC5 and AC10 against a log open to unlisted readers."""

    def _wide(self, scope: str, venue_owner: str) -> str:
        self.three(venue_owner=venue_owner)
        self.restricted()
        self.everyone()
        source = self.document("aaaa0000c0c5", scope)
        self.audiences(scope, scope)
        return source

    def test_a_source_hidden_only_from_an_unlisted_log_reader_refuses_the_owner_message(self):
        source = self._wide("private", "scribe")
        before = self.written()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertNotEqual(code, 0, f"a message naming a restricted source was sent:\n{out}")
        self.assertIn(UNSAFE_WORDS, err)
        self.assertNotIn(source, self.bus_text(), "the restricted source's uid reached the shared log")
        self.assertEqual(self.written(), before, "a refused proposal wrote something")

    def test_CONTROL_the_same_source_with_every_log_reader_permitted_is_sent(self):
        source = self._wide("ship", "scribe")
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertEqual(code, 0, err)
        row = self.s.rows(str(self.named(PROJECT)))[-1]
        self.assertEqual((row["item_status"], row["item_owner"], row["item_relates_to"]), ("proposed", "scribe", "r1"))
        sent = self.messages()
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0].get("subject"), sent[0]["data"].get("source"), sent[0]["data"].get("notified")),
                         (self.SCRIBE, source, "owner"))

    def test_a_fallback_project_owner_message_that_would_disclose_is_refused(self):
        source = self._wide("private", "mara")     # r1 owned by a person; the project by the researcher agent
        before = self.written()
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertNotEqual(code, 0, f"the fallback message was sent, or the owner recorded undelivered:\n{out}")
        self.assertIn(UNSAFE_WORDS, err)
        self.assertNotIn(source, self.bus_text())
        self.assertEqual(self.written(), before, "a refused proposal wrote something")

    def test_CONTROL_a_fallback_project_owner_message_on_a_permitted_source(self):
        source = self._wide("ship", "mara")
        code, out, err = self.main(self.INSIDE, *self.propose_args(source)[2:])
        self.assertEqual(code, 0, err)
        row = self.s.rows(str(self.named(PROJECT)))[-1]
        self.assertEqual(row["item_owner"], "mara")
        sent = self.messages()
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0].get("subject"), sent[0]["data"].get("notified"), sent[0]["data"].get("row")),
                         (ACTOR_UID, "project-owner", row["item_id"]))

    def test_a_person_named_owner_with_no_endpoint_is_a_board_only_proposal(self):
        """Neither owner has an endpoint, every list and project reader may read the source: the proposal is written,
        no message is sent, nothing on the log names the source, and its close keeps a scoped receipt that says
        undelivered (the log's unlisted reader may not know the source)."""
        self.three()
        self.restricted()
        self.everyone()
        self.persons()
        uid = self.file("closure.md", CLOSURE)
        self.audiences("private", "private", uid, "private")
        code, out, err = self.main(self.INSIDE, *self.propose_args(uid)[2:])
        self.assertEqual(code, 0, err)
        outcome = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(outcome.get("notified"), "undelivered")
        self.assertIn("tell the owner in person", out)
        row = self.s.rows(str(self.named(PROJECT)))[-1]
        self.assertEqual((row["item_id"], row["item_status"], row["item_owner"]), (outcome["row"], "proposed", "mara"))
        self.assertEqual(self.messages(), [], "a message was sent with no endpoint")
        self.assertNotIn(uid, self.bus_text(), "the source's uid reached the shared log")
        code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.events(RECEIPT_TYPE), [], "an identifying receipt event reached the shared log")
        self.assertNotIn(uid, self.bus_text())
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))
        kept = self.kept_receipts(uid)[-1]
        self.assertEqual((kept["proposals"], kept["notified"], kept["source_sha256"]),
                         ([row["item_id"]], "undelivered", self.fingerprint(uid)))


class _UnlistedLogReaderReceipts:
    """AC9 against a log open to unlisted readers: the same source, permitted to every reader of the log, and hidden
    from its unlisted reader only."""

    def _wide_source(self, scope: str) -> str:
        self.three()
        self.restricted()
        self.everyone()
        uid = self.file("parking.md", PARKING)
        # Project, list and source share one audience, so the segment rule passes and only the log's reader decides.
        self.audiences(scope, scope, uid, scope)
        return uid

    def test_a_source_hidden_only_from_an_unlisted_log_reader_keeps_a_scoped_receipt(self):
        uid = self._wide_source("private")
        code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.events(RECEIPT_TYPE), [], "an identifying receipt event reached the shared log")
        self.assertNotIn(uid, self.bus_text())
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))
        kept = self.kept_receipts(uid)[-1]
        self.assertEqual({k: kept.get(k) for k in ("project", "source", "source_sha256", "proposals", "notified")},
                         {"project": PROJECT, "source": uid, "source_sha256": self.fingerprint(uid), "proposals": [],
                          "notified": None})

    def test_CONTROL_the_same_source_permitted_to_every_log_reader_writes_the_ordinary_event(self):
        uid = self._wide_source("ship")
        code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertEqual(code, 0, out + err)
        receipts = self.events(RECEIPT_TYPE)
        self.assertEqual([e["data"]["source"] for e in receipts], [uid])
        self.assertEqual(self.kept_receipts(uid), [], "a scoped receipt was kept as well")
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# The independent read of aacf8e6bc4 (rv-s3-scratch/review.md), findings F1 to F7, each a case with its control
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class _ReviewOwners:
    """F1, F2, F6: who is an agent, a message that failed, an owner written with its generation."""

    def test_F1_a_name_with_an_agents_folder_and_no_identity_is_a_person_on_the_ladder(self):
        listed = self.three(venue_owner="mike")
        (self.root / "agents" / "mike").mkdir(parents=True)
        (self.root / "agents" / "mike" / "profile.md").write_text("A person's notes.\n", encoding="utf-8")
        uid = self.file("closure.md", CLOSURE)
        proc = self.propose(uid)
        self.assertEqual(proc.returncode, 0, f"an owner with a folder and no agent identity was refused:\n{proc.stderr}")
        outcome = self.last_json(proc)
        self.assertEqual(outcome.get("notified"), "project-owner", "the person was not passed down the ladder")
        self.assertEqual(self.s.rows(listed)[-1]["item_owner"], "mike")
        self.assertEqual([m.get("subject") for m in self.messages()], [ACTOR_UID])

    def test_F1_CONTROL_an_agent_identity_with_its_folder_is_messaged_as_the_owner(self):
        self.three(venue_owner="scribe")
        self.restricted()
        uid = self.file("closure.md", CLOSURE)
        outcome = self.last_json(self.ok(self.propose(uid)))
        self.assertEqual(outcome.get("notified"), "owner")
        self.assertEqual([m.get("subject") for m in self.messages()], [self.SCRIBE])

    def test_F6_an_owner_written_with_its_generation_is_that_agent(self):
        self.three(venue_owner=f"{ACTOR}-r12")
        uid = self.file("closure.md", CLOSURE)
        proc = self.ok(self.propose(uid))
        self.assertEqual(self.last_json(proc).get("notified"), "owner")
        self.assertNotIn("no agent", proc.stdout)
        sent = self.messages()
        self.assertEqual([(m.get("subject"), m["data"].get("notified")) for m in sent], [(ACTOR_UID, "owner")])

    def test_F6_CONTROL_a_hyphenated_person_name_stays_a_label(self):
        self.three(venue_owner="mary-jane")
        self.s.set_field(PROJECT, "owner", "mara")
        self.s.freshen([PROJECT])
        uid = self.file("closure.md", CLOSURE)
        proc = self.ok(self.propose(uid))
        self.assertEqual(self.last_json(proc).get("notified"), "undelivered")
        self.assertEqual(self.messages(), [])

    def _failing_send(self, uid: str) -> tuple:
        pd = self.pd()
        self.needs(pd, "_send_owner_message")
        from lib.project_inbox import _tool
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()

        def broken(*_a, **_k):
            raise OSError("bus unwritable at /secret/path")
        with mock.patch.object(pd, "_send_owner_message", broken), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = tool.main(["--studio", str(self.root), "--as", ACTOR, *self.propose_args(uid)])
        return code, out.getvalue(), err.getvalue()

    def test_F2_a_message_that_failed_is_said_truthfully_and_a_repeat_sends_it(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        code, out, err = self._failing_send(uid)
        row = self.s.rows(listed)[-1]
        self.assertEqual(row["item_status"], "proposed", "the row was not written")
        outcome = json.loads(out.strip().splitlines()[-1])
        self.assertNotEqual(outcome.get("notified"), "owner", "a message that was not sent is reported as sent")
        self.assertNotEqual(code, 0, "a proposal whose required message was not sent exits 0")
        self.assertIn("run the same propose again", out)
        self.assertNotIn("/secret/path", out + err)
        self.assertEqual(self.messages(), [])
        again = self.last_json(self.ok(self.propose(uid)))
        self.assertEqual((again.get("outcome"), again.get("row")), ("already proposed", row["item_id"]))
        sent = self.messages()
        self.assertEqual(len(sent), 1, "a repeat did not send the missing message")
        self.assertEqual(sent[0]["data"].get("row"), row["item_id"])
        self.assertEqual(len(self.s.rows(listed)), 4, "the repeat wrote a second row")

    def test_F2_CONTROL_a_repeat_after_a_sent_message_sends_nothing(self):
        self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.propose(uid))
        self.ok(self.propose(uid))
        self.assertEqual(len(self.messages()), 1)


class _ReviewSources:
    """F7: a proposal may cite only a source filed in its own project."""

    def test_F7_a_source_filed_in_another_project_is_refused(self):
        listed = self.three()
        other = self.file("closure.md", CLOSURE, project=SIBLING)
        before = self.written()
        proc = self.propose(other)
        self.assertNotEqual(proc.returncode, 0, "a source filed elsewhere was proposed")
        self.assertIn("not a source filed in this project", proc.stderr)
        self.assertEqual(self.written(), before)
        self.assertEqual(len(self.s.rows(listed)), 3)

    def test_F7_CONTROL_the_same_source_filed_in_this_project_is_proposed(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self.ok(self.propose(uid))
        self.assertEqual(len(self.s.rows(listed)), 4)


class _ReviewReceipts:
    """F3, F4, F5: every refusal of the close runs before anything is written; the operator gets the true reason and
    never a raw exception; a retry of the same version writes nothing."""

    def _edited_unrefreshed(self) -> str:
        self.three()
        uid = self.file("parking.md", PARKING)
        original = self.root / self.entry(uid)["original_path"]
        original.write_text(PARKING + "Edited after filing.\n", encoding="utf-8")
        return uid

    def test_F3_a_file_changed_and_not_refreshed_refuses_before_any_receipt(self):
        uid = self._edited_unrefreshed()
        before = self.written()
        proc = self.checked(PROJECT, (uid, self.fingerprint(uid)))
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(self.events(RECEIPT_TYPE), [], "a refused close left a receipt event")
        self.assertEqual(self.written(), before, "a refused close wrote something")
        self.assertIn("not refreshed", proc.stdout)
        self.assertEqual(self.pair_state(uid), ("unchecked", "unchecked"))

    def test_F4_the_scoped_path_gives_the_true_reason_not_the_audience_sentence(self):
        self.three()
        self.restricted()
        uid = self.file("parking.md", PARKING)
        self.audiences("ship", "ship", uid, "private")
        original = self.root / self.entry(uid)["original_path"]
        original.write_text(PARKING + "Edited after filing.\n", encoding="utf-8")
        code, out, err = self.main(self.INSIDE, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid))
        self.assertNotEqual(code, 0, out)
        self.assertIn("not refreshed", out)
        self.assertNotIn("entitled", out, "an audience reason was given for a file that changed")

    def test_F4_a_persistence_failure_on_the_ordinary_path_prints_no_raw_exception(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        from lib import import_pair
        from lib.project_inbox import _tool
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()

        def broken(*_a, **_k):
            raise OSError("disk full at /secret/path")
        with mock.patch.object(import_pair, "patch_pair", broken), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = tool.main(["--studio", str(self.root), "--as", ACTOR, "decisions", PROJECT, "checked", "--source",
                              uid, "--fingerprint", self.fingerprint(uid)])
        self.assertNotEqual(code, 0)
        self.assertNotIn("/secret/path", out.getvalue() + err.getvalue(), "a raw exception reached the operator")
        self.assertIn("its check stays open", out.getvalue())
        self.assertIn("could not be written", out.getvalue())
        self.assertEqual(self.pair_state(uid), ("unchecked", "unchecked"))
        # The retry the sentence asks for closes it from the receipt already written, and writes no second one.
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1, "the retry wrote a second receipt event")
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))

    def test_F5_a_retry_of_the_same_version_writes_nothing_even_after_a_new_decision(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        pair = (uid, self.fingerprint(uid))
        self.ok(self.checked(PROJECT, pair))
        self.record(PROJECT, "Doors open at nine", owner="mara")
        before = self.written()
        outcome = self.last_json(self.ok(self.checked(PROJECT, pair)))
        self.assertEqual(outcome["sources"][0]["outcome"], "already checked")
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1, "a retry of a checked version wrote a second receipt")
        self.assertEqual(self.written(), before)

    def test_F5_a_retry_is_answered_from_the_record_without_taking_the_receipt_path(self):
        """Later safeguards (the version's lock, the existing-receipt look) also stop a second receipt, so the test
        above stays green without the early answer. What only the early answer does: the retry carries no receipt."""
        self.three()
        uid = self.file("parking.md", PARKING)
        pair = (uid, self.fingerprint(uid))
        self.ok(self.checked(PROJECT, pair))
        retry = self.last_json(self.ok(self.checked(PROJECT, pair)))["sources"][0]
        self.assertEqual(retry["outcome"], "already checked")
        self.assertEqual([key for key in ("event", "receipt", "kind") if key in retry], [], retry)

    def test_F5_CONTROL_a_first_close_after_a_new_decision_lists_it(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        self.record(PROJECT, "Doors open at nine", owner="mara")
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        self.assertEqual(self.events(RECEIPT_TYPE)[0]["data"]["accepted_rows"], ["r1", "r2", "r3", "r4"])


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Argus A226's hold on 7e5c0db65a (step3-filing-gate-7e5c0db65a.md): one proposal, two owner messages (AC10); one source
# version, two receipts (AC9); a close whose index refresh failed reported as open (filing AC4). The interleavings are
# forced with real second processes of the Studio's own `tropo-project.py`, as Argus forced them.
# ─────────────────────────────────────────────────────────────────────────────────────────────────

#: Appended to a scratch Studio's lib/project_decisions.py. DECISION_TEST_PAUSE_AT=<function> pauses the process at
#: that function's first call (it writes DECISION_TEST_PAUSED, then waits for DECISION_TEST_RESUME to exist);
#: DECISION_TEST_ASKED=<path> is written when the process asks for any workspace lock that is not a list's own lock,
#: and <path>.got once it holds it.
DECISION_PAUSES = '''

import os as _t_os, time as _t_time
from pathlib import Path as _t_Path


def _t_pause_at(name):
    real = globals()[name]
    state = {"done": False}

    def paused(*args, **kwargs):
        if _t_os.environ.get("DECISION_TEST_PAUSE_AT") == name and not state["done"]:
            state["done"] = True
            _t_Path(_t_os.environ["DECISION_TEST_PAUSED"]).write_text("paused", encoding="utf-8")
            deadline = _t_time.monotonic() + 300
            while not _t_Path(_t_os.environ["DECISION_TEST_RESUME"]).exists() and _t_time.monotonic() < deadline:
                _t_time.sleep(0.02)
        return real(*args, **kwargs)
    globals()[name] = paused


for _t_name in ("_send_owner_message", "_emitter"):
    _t_pause_at(_t_name)

_t_real_lock = lock_transaction.exclusive_workspace_lock


@contextmanager
def _t_noting_lock(*args, **kwargs):
    asked, path = _t_os.environ.get("DECISION_TEST_ASKED"), kwargs.get("path")
    noted = bool(asked and path is not None and not _t_Path(path).name.startswith("list-"))
    if noted:
        _t_Path(asked).write_text(_t_Path(path).name, encoding="utf-8")
    with _t_real_lock(*args, **kwargs) as held:
        if noted:
            _t_Path(asked + ".got").write_text("got", encoding="utf-8")
        yield held


lock_transaction.exclusive_workspace_lock = _t_noting_lock
'''

#: A second process that holds one workspace lock until its stdin closes.
LOCK_HOLDER = ("import sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
               "from lib import lock_transaction\n"
               "with lock_transaction.exclusive_workspace_lock(path=Path(sys.argv[2])):\n"
               "    print('held', flush=True)\n    sys.stdin.read()\n")


@contextlib.contextmanager
def index_writer_fails_for(uid: str):
    """The index writer refuses every refresh that names `uid` (a full disk, a refused derivation input): the pair write
    lands, its index row does not follow. Every other refresh runs."""
    from lib import project_inbox
    real_tool = project_inbox._tool

    def tool(name):
        module = real_tool(name)
        if name == "tropo-rebuild-index":
            real = module.freshen_many

            def freshen_many(uids, *args, **kwargs):
                uids = list(uids)
                return 1 if uid in uids else real(uids, *args, **kwargs)
            module.freshen_many = freshen_many
        return module
    with mock.patch.object(project_inbox, "_tool", tool):
        yield


@contextlib.contextmanager
def index_writer_fails_once_for(uid: str):
    """The first refresh that names `uid` fails; every later one runs."""
    from lib import project_inbox
    real_tool, failed = project_inbox._tool, []

    def tool(name):
        module = real_tool(name)
        if name == "tropo-rebuild-index":
            real = module.freshen_many

            def freshen_many(uids, *args, **kwargs):
                uids = list(uids)
                if uid in uids and not failed:
                    failed.append(True)
                    return 1
                return real(uids, *args, **kwargs)
            module.freshen_many = freshen_many
        return module
    with mock.patch.object(project_inbox, "_tool", tool):
        yield failed


class _Interleaved:
    """Two runs of the Studio's own `tropo-project.py`: the first paused at one function, the second run while it waits,
    the first released once the second has finished or is WAITING for a lock (a run that waits for the first must not
    be left waiting out its bound; a run that takes a free lock is let finish first, as a run with no lock is)."""

    def plant_pauses(self) -> None:
        lib = self.s.tools / "lib" / "project_decisions.py"
        lib.write_text(lib.read_text(encoding="utf-8") + DECISION_PAUSES, encoding="utf-8")
        subprocess.run(["git", "add", "vault/tools"], cwd=self.root, check=True, capture_output=True)
        self.s.fx.studio.commit_sources("planted pauses")

    def _start(self, args, **env: str) -> subprocess.Popen:
        argv = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root), "--as", ACTOR]
        return subprocess.Popen(argv + list(args), cwd=self.root, env=dict(self.s.env(), **env),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def interleave(self, first, second, pause_at: str) -> tuple:
        """((exit, stdout, stderr) of the first, of the second)."""
        import tempfile
        marks = Path(tempfile.mkdtemp(prefix="interleave-"))
        self.addCleanup(shutil.rmtree, marks, True)
        paused, resume, asked = marks / "paused", marks / "resume", marks / "asked"
        one = self._start(first, DECISION_TEST_PAUSE_AT=pause_at, DECISION_TEST_PAUSED=str(paused),
                          DECISION_TEST_RESUME=str(resume))
        deadline = time.monotonic() + 300
        while not paused.exists() and one.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        if not paused.exists():
            resume.write_text("go", encoding="utf-8")
            out, err = one.communicate(timeout=300)
            self.fail(f"the first run never reached {pause_at}: exit {one.returncode}\n{out}\n{err}")
        two = self._start(second, DECISION_TEST_ASKED=str(asked))
        got = Path(str(asked) + ".got")
        deadline = time.monotonic() + 300
        while two.poll() is None and time.monotonic() < deadline:
            if asked.exists():
                waited = time.monotonic()
                while not got.exists() and two.poll() is None and time.monotonic() - waited < 2.0:
                    time.sleep(0.02)
                if not got.exists() and two.poll() is None:
                    break                      # the second waits for a lock the first holds: release the first
                asked.unlink()
                got.unlink(missing_ok=True)    # it took a free lock: let it run on
            time.sleep(0.05)
        resume.write_text("go", encoding="utf-8")
        first_out, first_err = one.communicate(timeout=300)
        second_out, second_err = two.communicate(timeout=300)
        return (one.returncode, first_out, first_err), (two.returncode, second_out, second_err)

    @contextlib.contextmanager
    def holding(self, path: Path):
        """Another process holds the lock at `path` for the block."""
        holder = subprocess.Popen([sys.executable, "-B", "-c", LOCK_HOLDER, str(TOOLS), str(path)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            self.assertEqual(holder.stdout.readline().strip(), "held", holder.stderr.read() if holder.poll() else "")
            yield
        finally:
            holder.stdin.close()
            holder.wait(timeout=60)

    def index_state(self, uid: str) -> tuple:
        """The decision-check state the derived index carries for `uid`: (its jsonl row's, its sqlite row's)."""
        import sqlite3
        rows = [json.loads(line) for line in (self.root / "vault" / "00-index.jsonl").read_text().splitlines()
                if uid in line]
        row = next((r for r in rows if r.get("uid") == uid), {})
        with contextlib.closing(sqlite3.connect(self.root / "vault" / "00-index.sqlite")) as db:
            found = db.execute("SELECT fm_json FROM entries WHERE uid=?", (uid,)).fetchone()
        return row.get("decision_check"), (json.loads(found[0]) if found else {}).get("decision_check")


class _OnceMessages(_Interleaved):
    """AC10: one proposal, one reply-required message to its owner, whichever runs of it interleave."""

    def test_a_repeat_while_the_first_send_waits_leaves_one_message(self):
        """Argus's interleaving: the first run is paused after its row is written and before its owner message; a second
        run of the same proposal finds the row and sends the missing message; the first then resumes."""
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self.plant_pauses()
        (code1, out1, err1), (code2, out2, err2) = self.interleave(
            self.propose_args(uid), self.propose_args(uid), "_send_owner_message")
        self.assertEqual((code1, code2), (0, 0), f"{out1}{err1}\n{out2}{err2}")
        self.assertEqual([r["item_status"] for r in self.s.rows(listed)].count("proposed"), 1, "two proposal rows")
        sent = self.messages()
        self.assertEqual(len(sent), 1, f"one proposal sent {len(sent)} owner messages")
        self.assertEqual((sent[0].get("subject"), sent[0]["data"].get("row")), (ACTOR_UID, self.s.rows(listed)[-1]["item_id"]))

    def test_two_recoveries_of_a_lost_message_send_it_once(self):
        """The send failed; two repeats run at once, the first paused just before its send."""
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self._failing_send(uid)
        self.assertEqual(self.messages(), [])
        self.plant_pauses()
        (code1, out1, err1), (code2, out2, err2) = self.interleave(
            self.propose_args(uid), self.propose_args(uid), "_send_owner_message")
        self.assertEqual((code1, code2), (0, 0), f"{out1}{err1}\n{out2}{err2}")
        self.assertEqual(len(self.s.rows(listed)), 4)
        self.assertEqual(len(self.messages()), 1, "two recoveries each sent the lost message")

    def test_a_send_that_waits_out_another_says_the_row_is_written_and_sends_nothing(self):
        listed = self.three()
        uid = self.file("closure.md", CLOSURE)
        self._failing_send(uid)
        row = self.s.rows(listed)[-1]["item_id"]
        pd = self.pd()
        self.needs(pd, "_once_path", "ONCE_TIMEOUT_S")
        with self.holding(pd._once_path(self.root, "proposal", listed, row)), \
                mock.patch.object(pd, "ONCE_TIMEOUT_S", 0.5):
            outcome = pd.propose(self.root, PROJECT, replaces="r1", text="The workshop is held at the Town Hall",
                                 source=uid, first_line=3, last_line=4, why="The Old Mill is closed", actor=ACTOR,
                                 viewer=ACTOR_UID)
        self.assertTrue(outcome.get("message_error"), f"a wait that ran out was reported as done: {outcome}")
        self.assertIn(f"{row} is written", outcome.get("said", ""))
        self.assertIn("run the same propose again", outcome.get("said", ""))
        self.assertEqual(self.messages(), [], "a run that could not take the proposal's lock sent its message")
        self.ok(self.propose(uid))
        self.assertEqual(len(self.messages()), 1, "the message was not sent once the lock was free")


class _OnceReceipts(_Interleaved):
    """AC9: one ordinary receipt per source version, whichever closes of it interleave; filing AC4: a close whose index
    row did not follow says what persisted, and its retry repairs the row."""

    def test_two_closes_of_one_version_at_once_keep_one_receipt(self):
        """Argus's interleaving: the first close is paused after its receipt lookup; the second saves a receipt and
        marks the pair checked; the first then resumes."""
        self.three()
        uid = self.file("parking.md", PARKING)
        pair = ["decisions", PROJECT, "checked", "--source", uid, "--fingerprint", self.fingerprint(uid)]
        self.plant_pauses()
        (code1, out1, err1), (code2, out2, err2) = self.interleave(pair, pair, "_emitter")
        self.assertEqual((code1, code2), (0, 0), f"{out1}{err1}\n{out2}{err2}")
        receipts = [e for e in self.events(RECEIPT_TYPE) if e["data"]["source"] == uid]
        self.assertEqual(len(receipts), 1, f"one source version has {len(receipts)} receipts")
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))
        outcomes = sorted(self.last_json(subprocess.CompletedProcess([], 0, out, ""))["sources"][0]["outcome"]
                          for out in (out1, out2))
        self.assertEqual(outcomes, ["already checked", "checked"])

    def test_a_retry_after_a_new_decision_reuses_the_receipt_of_that_version(self):
        """The receipt was written and the state write failed; a decision is recorded; the retry closes the same
        version from the receipt already written."""
        self.three()
        uid = self.file("parking.md", PARKING)
        fingerprint = self.fingerprint(uid)
        from lib import import_pair
        from lib.project_inbox import _tool
        tool = _tool("tropo-project")

        def broken(*_a, **_k):
            raise OSError("disk full")
        with mock.patch.object(import_pair, "patch_pair", broken), contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            tool.main(["--studio", str(self.root), "--as", ACTOR, "decisions", PROJECT, "checked", "--source", uid,
                       "--fingerprint", fingerprint])
        self.assertEqual((len(self.events(RECEIPT_TYPE)), self.pair_state(uid)), (1, ("unchecked", "unchecked")))
        self.record(PROJECT, "Doors open at nine", owner="mara")
        self.ok(self.checked(PROJECT, (uid, fingerprint)))
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1, "a retry of one version wrote a second receipt")
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))

    def test_a_close_that_waits_out_another_writes_nothing_and_says_so(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        fingerprint = self.fingerprint(uid)
        pd = self.pd()
        self.needs(pd, "_once_path", "ONCE_TIMEOUT_S")
        before = self.written()
        with self.holding(pd._once_path(self.root, "receipt", uid, fingerprint)), \
                mock.patch.object(pd, "ONCE_TIMEOUT_S", 0.5):
            result = pd.checked(self.root, PROJECT, sources=[(uid, fingerprint)], actor=ACTOR, viewer=ACTOR_UID)
        item = result["sources"][0]
        self.assertNotIn(item["outcome"], ("checked", "already checked", "not marked"), item)
        self.assertIn("another run", item.get("said", ""))
        self.assertIn("no receipt", item.get("said", ""))
        self.assertEqual(self.written(), before, "a close that could not take the version's lock wrote something")
        self.ok(self.checked(PROJECT, (uid, fingerprint)))
        self.assertEqual((len(self.events(RECEIPT_TYPE)), self.pair_state(uid)), (1, ("checked", "checked")))

    def test_an_index_failure_after_the_close_says_it_is_checked_and_a_retry_repairs_the_index(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        fingerprint = self.fingerprint(uid)
        from lib.project_inbox import _tool
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()
        with index_writer_fails_for(uid), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(["--studio", str(self.root), "--as", ACTOR, "decisions", PROJECT, "checked", "--source",
                              uid, "--fingerprint", fingerprint])
        item = json.loads(out.getvalue().strip().splitlines()[-1])["sources"][0]
        # What persisted: the receipt and both files of the pair. The report says exactly that.
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1)
        self.assertEqual((item["outcome"], item.get("index")), ("checked", "pending"), item)
        self.assertIn(f"{uid} is checked", item["said"])
        self.assertNotIn("stays open", item["said"])
        self.assertNotEqual(code, 0, "a close whose index row is pending reported done")
        self.assertEqual(self.index_state(uid), ("unchecked", "unchecked"), "fixture: the index row did not lag")
        retry = self.last_json(self.ok(self.checked(PROJECT, (uid, fingerprint))))["sources"][0]
        self.assertEqual((retry["outcome"], retry.get("index")), ("already checked", "refreshed"), retry)
        self.assertEqual(self.index_state(uid), ("checked", "checked"), "the retry did not repair the index row")
        self.assertEqual(len(self.events(RECEIPT_TYPE)), 1)

    def test_CONTROL_a_retry_whose_index_agrees_refreshes_nothing(self):
        self.three()
        uid = self.file("parking.md", PARKING)
        pair = (uid, self.fingerprint(uid))
        self.ok(self.checked(PROJECT, pair))
        index = [(self.root / "vault" / name).read_bytes() for name in ("00-index.jsonl", "00-index.sqlite")]
        retry = self.last_json(self.ok(self.checked(PROJECT, pair)))["sources"][0]
        self.assertEqual(retry["outcome"], "already checked")
        self.assertNotEqual(retry.get("index"), "refreshed")
        self.assertEqual([(self.root / "vault" / name).read_bytes() for name in ("00-index.jsonl", "00-index.sqlite")],
                         index, "a retry of a closed version whose index agrees wrote the index")


class ProposeWritesOnePointerRow(_ReviewSources, ProposeWritesOnePointerRow):  # noqa: F811
    """AC5, with the independent read's F7."""


class OwnerMessageAndKeeperFallback(_OnceMessages, _ReviewOwners, _UnlistedLogReaderMessages,  # noqa: F811
                                    OwnerMessageAndKeeperFallback):
    """AC10, with the unlisted-log-reader gate cases (Argus A225, step3-restricted-sources.md), the independent
    read's F1, F2 and F6, and Argus A226's interleavings (one proposal, one message)."""


class CheckedReceiptEvenAtZero(_OnceReceipts, _ReviewReceipts, _UnlistedLogReaderReceipts,  # noqa: F811
                               CheckedReceiptEvenAtZero):
    """AC9, with the unlisted-log-reader gate cases (Argus A225, step3-restricted-sources.md), the independent
    read's F3, F4 and F5, and Argus A226's interleavings and index failure (one receipt per version)."""


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC12
# ─────────────────────────────────────────────────────────────────────────────────────────────────

#: A sentence planted in the cited lines (AC12's control): it must never reach the board.
MARKER = "The kestrel nests above the north door."
MARKED = ("# Closure notice\n\n" + "The Old Mill is closed for repairs in March. " + MARKER + "\n"
          "The workshop moves to the Town Hall.\nParking is behind the hall.\n")
PRESERVED = "<!-- tropo:board:preserved -->"


class BoardShowsPointersNotQuotes(_Step3):
    """AC12, through the Studio's own `tropo-project.py board`: each accepted decision with its owner; under it each
    open proposal with who proposed it, its source title and uid, line range and evidence hash, waiting for the
    decision's owner; superseded and declined rows in a short history, newest first; an empty list in one line. The
    board carries none of the cited passage's text, and no row can forge the board's structure."""

    def board_text(self) -> str:
        self.ok(self.s.project("board", PROJECT))
        return (self.root / "projects" / "spring workshop" / "spring workshop-board.md").read_text(encoding="utf-8")

    def section(self, text: str) -> list:
        """The lines of the board's decisions section, from its heading to the next heading."""
        lines = text.splitlines()
        self.assertIn("## Decisions", lines, text)
        start = lines.index("## Decisions") + 1
        end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
        return lines[start:end]

    def board_file(self) -> Path:
        return self.root / "projects" / "spring workshop" / "spring workshop-board.md"

    def test_a_recorded_decision_is_on_the_board_without_a_second_command(self):
        """Vela's plain-agent run, 8 December: record left the board as it was, so a person saw no decision."""
        done = self.record(PROJECT, "The workshop starts at ten", owner="alice")
        self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1]).get("board"), "refreshed", done.stdout)
        self.assertTrue(self.board_file().is_file(), "record rendered no board")
        self.assertIn("The workshop starts at ten", self.board_file().read_text(encoding="utf-8"))

    def test_a_board_that_cannot_render_leaves_one_saved_decision_and_names_the_retry(self):
        """Argus A226's ruling: the save is reported as saved, with the board command to retry; the retry shows the
        one row and records nothing."""
        board = self.board_file()
        board.parent.mkdir(parents=True, exist_ok=True)
        board.write_text("a board someone edited: the preserved markers are gone\n", encoding="utf-8")
        done = self.record(PROJECT, "The workshop starts at ten", owner="alice")
        self.assertEqual(json.loads(done.stdout.strip().splitlines()[-1]).get("board"), "not refreshed", done.stdout)
        for words in ("the decision IS recorded", f"board {PROJECT}", "Do not record it again"):
            self.assertIn(words, done.stderr)
        listed = str(self.named(PROJECT))
        self.assertEqual(len(self.s.rows(listed)), 1)
        board.unlink()
        self.assertEqual(self.board_text().count("The workshop starts at ten"), 1)
        self.assertEqual(len(self.s.rows(listed)), 1, "the retry recorded a second row")

    def checks_section(self) -> str:
        """The board file's decision-check section, as it stands on disk: no render is asked for here."""
        text = self.board_file().read_text(encoding="utf-8")
        return text.split("## Decision checks", 1)[1].split("\n## ", 1)[0] if "## Decision checks" in text else ""

    def test_a_proposal_is_on_the_board_without_a_second_command(self):
        self.three()
        uid = self.file("closure.md", MARKED)
        self.assertNotIn("proposal r4", self.board_file().read_text(encoding="utf-8"))
        done = self.propose(uid, first=3, last=4)
        self.assertEqual(self.last_json(done).get("board"), "refreshed", done.stdout)
        self.assertIn("proposal r4", self.board_file().read_text(encoding="utf-8"))

    def test_a_checked_source_leaves_the_boards_unchecked_list_without_a_second_command(self):
        self.three()
        uid = self.file("closure.md", MARKED)
        self.ok(self.s.project("board", PROJECT))
        self.assertIn(uid, self.checks_section(), "premise: the board lists the new source as unchecked")
        done = self.checked(PROJECT, (uid, self.fingerprint(uid)))
        self.assertEqual(self.last_json(done).get("board"), "refreshed", done.stdout)
        self.assertNotIn(uid, self.checks_section())

    def test_a_board_that_cannot_render_says_the_proposal_and_the_check_are_recorded(self):
        listed = self.three()
        uid = self.file("closure.md", MARKED)
        self.board_file().write_text("a board someone edited: the preserved markers are gone\n", encoding="utf-8")
        for done, saved, again in (
                (self.propose(uid, first=3, last=4), "the proposal IS recorded", "Do not propose it again"),
                (self.checked(PROJECT, (uid, self.fingerprint(uid))), f"the check IS recorded for {uid}",
                 f"Do not check {uid} again")):
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual(self.last_json(done).get("board"), "not refreshed", done.stdout)
            for words in (saved, f"board {PROJECT}", again):
                self.assertIn(words, done.stderr)
        self.assertEqual(len(self.s.rows(listed)), 4)
        receipts, messages = len(self.events("tropo.project.decisions_checked")), len(self.messages())
        self.assertEqual(receipts, 1, "premise: the check left its one receipt on the bus")
        # The named retry draws what is saved and writes no second proposal, owner message or receipt.
        self.board_file().unlink()
        self.assertEqual(self.board_text().count("proposal r4"), 1)
        self.assertNotIn(uid, self.checks_section())
        self.assertEqual((len(self.s.rows(listed)), len(self.events("tropo.project.decisions_checked")),
                          len(self.messages())), (4, receipts, messages))

    def test_an_index_row_the_redraw_repairs_is_not_reported_pending(self):
        """Argus A226's hold at f5e25f0d4f: one failed refresh, repaired by the redraw, still exited 1 as pending."""
        self.three()
        uid = self.file("closure.md", MARKED)
        from lib.project_inbox import _tool
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()
        with index_writer_fails_once_for(uid) as failed, contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = tool.main(["--studio", str(self.root), "--as", ACTOR, "decisions", PROJECT, "checked", "--source",
                              uid, "--fingerprint", self.fingerprint(uid)])
        self.assertTrue(failed, "premise: the close's own refresh never failed")
        item = self.last_json(subprocess.CompletedProcess([], code, out.getvalue(), err.getvalue()))["sources"][0]
        self.assertEqual((code, item["outcome"], item.get("index")), (0, "checked", "refreshed"), out.getvalue())
        self.assertNotIn("pending;", item.get("said", ""))
        self.assertNotIn("run the same command again", out.getvalue() + err.getvalue())
        self.assertEqual(_Interleaved.index_state(self, uid), ("checked", "checked"))
        self.assertEqual(len(self.events("tropo.project.decisions_checked")), 1)

    def test_an_index_that_is_gone_or_lacks_the_row_is_never_read_as_refreshed(self):
        """Argus A226's hold at 8154910812: the primary index vanished after the write and the source read refreshed."""
        self.three()
        from lib import project_inbox
        real_tool = project_inbox._tool
        primary = self.root / "vault" / "00-index.jsonl"

        def vanishes(uid):
            primary.unlink(missing_ok=True)

        def loses_the_row(uid):
            primary.write_text("".join(line for line in primary.read_text(encoding="utf-8").splitlines(True)
                                       if uid not in line), encoding="utf-8")

        # Both filed before either is harmed: a damaged index refuses the next filing.
        filed = [self.file(f"closure{number}.md", MARKED + f"\nCopy {number}.\n") for number in range(2)]
        for uid, harm in zip(filed, (loses_the_row, vanishes)):
            def tool(name, uid=uid, harm=harm):
                module = real_tool(name)
                if name == "tropo-rebuild-index":
                    def freshen_many(uids, *args, **kwargs):
                        harm(uid)
                        return 1
                    module.freshen_many = freshen_many
                return module

            out, err = io.StringIO(), io.StringIO()
            command = real_tool("tropo-project")
            with mock.patch.object(project_inbox, "_tool", tool), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                code = command.main(["--studio", str(self.root), "--as", ACTOR, "decisions", PROJECT, "checked",
                                     "--source", uid, "--fingerprint", self.fingerprint(uid)])
            item = self.last_json(subprocess.CompletedProcess([], code, out.getvalue(), err.getvalue()))["sources"][0]
            with self.subTest(harm.__name__):
                self.assertEqual((item["outcome"], item.get("index")), ("checked", "pending"), out.getvalue())
                self.assertNotEqual(code, 0)

    def test_a_mixed_batch_names_what_is_saved_and_what_still_needs_checking(self):
        self.three()
        kept, stale = self.file("closure.md", MARKED), self.file("parking.md", PARKING)
        self.board_file().write_text("a board someone edited: the preserved markers are gone\n", encoding="utf-8")
        done = self.checked(PROJECT, (kept, self.fingerprint(kept)), (stale, "0" * 64))
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        for words in (f"the check IS recorded for {kept};", f"Do not check {kept} again.", f"NOT checked: {stale}.",
                      "Run the worksheet again",
                      f"\n  python3 vault/tools/tropo-project.py --as {ACTOR} board {PROJECT}\n"):
            self.assertIn(words, done.stderr)
        self.assertNotIn(f"Do not check {stale}", done.stderr)
        self.board_file().unlink()
        self.ok(self.s.project("board", PROJECT))
        self.assertEqual(len(self.events("tropo.project.decisions_checked")), 1)
        self.assertEqual((self.pair_state(kept), self.pair_state(stale)),
                         (("checked", "checked"), ("unchecked", "unchecked")))
        self.assertIn(stale, self.checks_section())

    def test_each_decision_with_its_owner_and_its_proposal_as_a_pointer(self):
        listed = self.three()
        uid = self.file("closure.md", MARKED)
        self.ok(self.propose(uid, first=3, last=4))
        evidence = self.s.rows(listed)[-1]["item_evidence"]
        section = self.section(self.board_text())
        decisions = [line for line in section if line.startswith("- r")]
        self.assertEqual([line.split(" — ")[0] for line in decisions], ["- r1", "- r2", "- r3"], section)
        for line, (text, owner) in zip(decisions, (("The workshop is held at the Old Mill", ACTOR),
                                                   ("Attendance is capped at forty", "mara"),
                                                   ("Lunch is a cold buffet", ACTOR))):
            self.assertIn(text, line)
            self.assertIn(f"owner {owner}", line)
            self.assertIn("in force from ", line)
        # The proposal sits directly under r1, and nowhere else.
        r1 = section.index(decisions[0])
        self.assertTrue(section[r1 + 1].startswith("  - proposal r4"), section)
        self.assertEqual(len([line for line in section if "proposal r4" in line]), 1, section)
        pointer = section[r1 + 1]
        for fact in (f"proposed by {ACTOR}", "closure.md", f"`{uid}`", "lines 3-4",
                     f"`{evidence['lines_sha256']}`", f"waiting for {ACTOR}"):
            self.assertIn(fact, pointer)
        self.assertRegex(pointer, r"\]\([^)]*" + uid + r"[^)]*\.md\)", "the source title does not link its record")

    def test_the_board_carries_no_text_of_the_cited_passage_CONTROL_the_reader_does(self):
        """The proposer quoted the cited sentence in the proposal's own words and reason, as an agent may: the board
        still carries none of it, because a proposal is shown as a pointer."""
        self.three()
        uid = self.file("closure.md", MARKED)
        self.ok(self.propose(uid, first=3, last=4, text=f"Move it; the notice says: {MARKER}",
                             why=f"the notice says: {MARKER}"))
        board = self.board_text()
        self.assertIn(f"`{uid}`", board, "the proposal is not on the board at all")
        self.assertNotIn(MARKER, board)
        self.assertNotIn("kestrel", board)
        self.assertNotIn("The workshop moves to the Town Hall", board)
        read = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-evidence.py"), "--as", ACTOR_UID, "read",
                               uid, "3", "2"], cwd=self.root, capture_output=True, text=True, env=self.s.env(),
                              timeout=300)
        self.assertEqual(read.returncode, 0, read.stdout + read.stderr)
        self.assertIn(MARKER, read.stdout, "control: the evidence reader does not show the planted sentence")

    def test_a_proposal_no_agent_is_told_of_still_waits_for_its_owner_on_the_board(self):
        """AC10: the board shows the proposal as waiting for its owner in every case, the undelivered one included."""
        self.three()
        self.persons()
        uid = self.file("closure.md", MARKED)
        self.assertEqual(self.last_json(self.ok(self.propose(uid)))["notified"], "undelivered")
        section = self.section(self.board_text())
        pointer = [line for line in section if line.startswith("  - proposal r4")]
        self.assertEqual(len(pointer), 1, section)
        self.assertIn("waiting for mara", pointer[0])

    def test_superseded_and_declined_rows_are_a_short_history_newest_first(self):
        listed = self.three()
        uid = self.file("closure.md", MARKED)
        evidence = self.reader_cite(uid, 3, 4)
        pointer = {"source": uid, "first_line": 3, "last_line": 4, "lines_sha256": evidence["slice_sha256"],
                   "source_sha256": evidence["source_hash"]}
        self.plant(listed, self.s.rows(listed) + [
            {"item_id": "r4", "item_text": "The workshop was held at the Barn", "item_owner": ACTOR,
             "item_status": "superseded", "item_accepted_at": "2026-10-01T09:00:00Z",
             "item_superseded_at": "2026-11-01T09:00:00Z"},
            {"item_id": "r5", "item_text": MARKER, "item_owner": ACTOR, "item_status": "declined",
             "item_relates_to": "r1", "item_evidence": pointer, "item_why": MARKER, "item_added_by": ACTOR,
             "item_changed_at": "2026-11-15T09:00:00Z"},
            {"item_id": "r6", "item_text": "Lunch was a hot buffet", "item_owner": ACTOR,
             "item_status": "superseded", "item_accepted_at": "2026-09-01T09:00:00Z",
             "item_superseded_at": "2026-12-01T09:00:00Z"}])
        board = self.board_text()
        section = self.section(board)
        self.assertIn("History, newest first:", section)
        history = section[section.index("History, newest first:") + 1:]
        rows = [line for line in history if line.startswith("- ")]
        self.assertEqual(len(rows), 3, section)
        self.assertTrue(rows[0].startswith("- r6 — superseded — Lunch was a hot buffet"), rows)
        self.assertIn("in force from 2026-09-01T09:00:00Z to 2026-12-01T09:00:00Z", rows[0])
        self.assertTrue(rows[1].startswith("- declined proposal r5 against r1"), rows)
        self.assertIn(f"`{uid}`", rows[1])
        self.assertTrue(rows[2].startswith("- r4 — superseded — The workshop was held at the Barn"), rows)
        for row in ("r4", "r5", "r6"):
            self.assertFalse(any(line.startswith(f"- {row} —") for line in section[:section.index("History, newest first:")]),
                             f"{row} is shown as in force")
        self.assertNotIn(MARKER, board, "a declined proposal's own words reached the board")

    def test_an_empty_list_prints_one_line(self):
        listed = self.three()
        self.plant(listed, [])
        section = [line for line in self.section(self.board_text()) if line.strip()]
        self.assertEqual(section, [f"No decisions are recorded in the decision list `{listed}`."])

    def test_a_project_that_names_no_list_is_told_how_the_first_record_creates_it(self):
        """Filing spec AC2 on the board: a project made before the list shows no decisions section, and the board says
        the project names no decision list and that the first decisions record creates it."""
        self.assertIsNone(self.named(PROJECT))
        board = self.board_text()
        self.assertNotIn("## Decisions\n", board)
        self.assertIn("names no decision list", board)
        self.assertIn(f"decisions {PROJECT} record", board)

    def test_no_row_can_forge_the_boards_structure(self):
        listed = self.three()
        forged = ("Venue\n## Forged heading\r\n" + PRESERVED + " - forged item\x85[link](http://x.example)"
                  " <script>")
        self.plant(listed, self.s.rows(listed) + [
            {"item_id": "r4", "item_text": forged, "item_owner": "eve\n## Owner heading", "item_status": "accepted"}])
        for _ in range(2):   # the second render reads the first's preserved markers back
            board = self.board_text()
            self.assertEqual(board.count(PRESERVED), 2, board)
            lines = board.splitlines()
            self.assertFalse([line for line in lines if line.startswith(("## Forged", "## Owner", "- forged"))], board)
            self.assertNotRegex(board, r"(?<!\\)\[link\]\(", "a row's text became a link")
            self.assertNotIn("<script>", board)
            mine = [line for line in lines if line.startswith("- r4 — ")]
            self.assertEqual(len(mine), 1, board)
            self.assertIn("Forged heading", mine[0])

    def test_a_proposal_citing_a_source_a_reader_may_not_see_shows_no_pointer(self):
        """The disclosure boundary, for the board's whole readership: the project and list are public, the cited source
        is private, so the public reader and the outsider may not see it. The row is shown withheld: no source uid,
        title or hash. Control: the same row citing a public source shows its pointer."""
        from lib.project_inbox import _tool
        from lib.viewer_projection import ViewerProjection
        listed = self.three()
        self.restricted()
        hidden = self.document("aaaa0000c0c3", "private", body=MARKED)
        shown = self.document("aaaa0000c0c5", "ship", body=MARKED + "Signed, the office.\n")
        self.audiences("ship", "ship")

        def pointer(source):
            cited = self.reader_cite(source, 3, 4)
            return {"source": source, "first_line": 3, "last_line": 4, "lines_sha256": cited["slice_sha256"],
                    "source_sha256": cited["source_hash"]}
        self.plant(listed, self.s.rows(listed) + [
            {"item_id": "r4", "item_text": "Venue: Town Hall", "item_owner": ACTOR, "item_status": "proposed",
             "item_relates_to": "r1", "item_evidence": pointer(hidden), "item_why": "closed", "item_added_by": ACTOR},
            {"item_id": "r5", "item_text": "Venue: Town Hall", "item_owner": ACTOR, "item_status": "proposed",
             "item_relates_to": "r1", "item_evidence": pointer(shown), "item_why": "closed", "item_added_by": ACTOR}])
        built = self.projection()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(ViewerProjection, "from_repo_root", side_effect=lambda *a, **k: built), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = _tool("tropo-project").main(["--studio", str(self.root), "--as", ACTOR, "board", PROJECT])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        board = (self.root / "projects" / "spring workshop" / "spring workshop-board.md").read_text(encoding="utf-8")
        section = self.section(board)
        withheld = [line for line in section if line.startswith("  - proposal r4")]
        control = [line for line in section if line.startswith("  - proposal r5")]
        self.assertEqual((len(withheld), len(control)), (1, 1), section)
        self.assertIn("withheld", withheld[0])
        self.assertNotIn(hidden, board, "the board named a source its readers may not all see")
        self.assertIn(f"`{shown}`", control[0])
        self.assertNotIn(MARKER, board)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Argus A226, stale-proposal-warning-ruling.md (8 December 2026; Metis G161 into v1.105): warn when a proposal cites a
# clearly older source. 1: the shared date rule on `decisions show`, text and JSON, before a proposal. 2: at `propose`,
# the cited version's stored STATED date against the target's accepted time, read under the list lock, at each value's
# own precision and offset; every case where the order cannot be told gives no finding. 3: the two dates and the warning
# in the proposal result, the chronology saved in `item_note` and shown on `decisions show` under the source disclosure
# gate. The writer still saves the proposal; the owner message stays pointer-only; the `checked` receipt is unchanged.
# ─────────────────────────────────────────────────────────────────────────────────────────────────

#: What every saved chronology begins with.
NOTE_PREFIX = "Date check at proposal:"
#: A source that states its own date, clearly older than any decision recorded in these tests.
APRIL = "Date: 2026-04-02\n\n" + CLOSURE


def _dated(date: str) -> str:
    """A Markdown source whose first line states `date` as its own (the `Date:` line route of the shared reader)."""
    return f"Date: {date}\n\n" + CLOSURE


class SourceDateOrderIsClearOnly(unittest.TestCase):
    """Ruling point 2's comparison, on the values alone: a source date is clearly older than an accepted time only when
    every instant the source's date can name, at its own precision and offset, is before every instant the accepted
    time can name. A calendar date and a time written without an offset could be in any zone; anything that is not one
    whole date or stamp is no evidence at all."""

    ACCEPTED = "2026-06-01T10:00:00.000000Z"

    def test_a_date_check_that_fails_finds_nothing_and_never_raises(self):
        pd = importlib.import_module("lib.project_decisions")
        with mock.patch.object(pd, "_cited_version_date", side_effect=RuntimeError("unexpected")):
            dates, note = pd._date_finding(Path("."), "aaaa00000001", {}, {"item_accepted_at": self.ACCEPTED}, "r1")
        self.assertEqual((dates["source_date"], dates["source_date_basis"], dates["clearly_older"], note),
                         (None, "unknown", False, None))

    def older(self, source, accepted=ACCEPTED) -> bool:
        try:
            pd = importlib.import_module("lib.project_decisions")
        except ImportError as exc:
            self.fail(f"lib.project_decisions is not importable ({exc})")
        self.assertTrue(hasattr(pd, "_clearly_older"), "project_decisions has no _clearly_older")
        return pd._clearly_older(source, accepted)

    def test_a_calendar_date_days_before_is_clearly_older(self):
        self.assertTrue(self.older("2026-04-02", "2026-12-08T10:11:12.123456Z"))
        self.assertTrue(self.older("2026-05-30"))

    def test_CONTROL_the_same_day_and_the_day_before_a_morning_acceptance_are_not(self):
        """A calendar day lasts from UTC+14 to UTC-12: 31 May is still 31 May somewhere at 10:00 UTC on 1 June."""
        self.assertFalse(self.older("2026-06-01"))
        self.assertFalse(self.older("2026-05-31"))

    def test_an_offset_is_kept_in_both_directions(self):
        self.assertTrue(self.older("2026-06-01T11:30:00+02:00"), "09:30 UTC is before 10:00 UTC")
        self.assertTrue(self.older("2026-06-01T11:30+0200"))
        self.assertFalse(self.older("2026-06-01T09:00:00-03:00"), "12:00 UTC is after 10:00 UTC")
        self.assertFalse(self.older("2026-06-01T09:00-0300"))

    def test_CONTROL_a_stated_utc_time_is_compared_as_written(self):
        self.assertTrue(self.older("2026-06-01T09:59Z"), "the minute 09:59 ends at 10:00:00")
        self.assertFalse(self.older("2026-06-01T10:00Z"))
        self.assertFalse(self.older("2026-06-01T10:00:00.000000Z"), "the same instant is not older")

    def test_a_time_without_an_offset_is_ambiguous_by_a_day(self):
        morning = "2026-06-02T06:00:00.000000Z"
        self.assertFalse(self.older("2026-06-01T20:00", morning), "20:00 at UTC-12 is 08:00 UTC on 2 June")
        self.assertFalse(self.older("2026-06-01T20:00-00:00", morning), "-00:00 says the offset is unknown")
        self.assertTrue(self.older("2026-05-31T20:00", morning))

    def test_a_newer_source_is_not_older(self):
        self.assertFalse(self.older("2026-04-02", "2026-03-01T10:00:00.000000Z"))

    def test_what_is_not_one_whole_date_is_no_evidence(self):
        for value in ("2026-04-31", "2026-4-2", "2026-04-02 or so", "April 2, 2026", "2026-04-02T25:00Z",
                      "2026-04-02T10:00+2500", "", None, 20260402, "unknown", " 2026-04-02x"):
            self.assertFalse(self.older(value), f"{value!r} was read as a date")

    def test_an_accepted_time_that_is_missing_or_not_a_time_is_no_evidence(self):
        for value in (None, "", "unknown", "yesterday", "2026-13-01T10:00:00Z"):
            self.assertFalse(self.older("2026-04-02", value), f"{value!r} was read as an accepted time")


class ProposalWarnsOnAClearlyOlderSource(_Step3):
    """Ruling points 1 to 3 through the Studio's own tools, and every control the ruling names."""

    def accepted_at(self, value) -> None:
        """Plant r1's recorded accepted time (None removes it, as a legacy row has none)."""
        listed = str(self.named(PROJECT))
        rows = self.s.rows(listed)
        for row in rows:
            if row["item_id"] == "r1":
                if value is None:
                    row.pop("item_accepted_at", None)
                else:
                    row["item_accepted_at"] = value
        self.plant(listed, rows)

    def outcome(self, proc) -> dict:
        outcome = self.last_json(self.ok(proc))
        self.assertIn(outcome.get("outcome"), ("proposed", "already proposed"), proc.stdout)
        return outcome

    def warned(self, proc) -> dict:
        """A proposal written WITH the warning: both dates, the saved chronology, the warning printed."""
        outcome = self.outcome(proc)
        self.assertTrue((outcome.get("dates") or {}).get("clearly_older"), f"no finding: {outcome}")
        warning = outcome.get("date_warning")
        self.assertTrue(isinstance(warning, str) and warning.startswith(NOTE_PREFIX), f"no warning: {outcome}")
        self.assertIn("WARNING", proc.stdout)
        row = {r["item_id"]: r for r in self.s.rows(str(self.named(PROJECT)))}[outcome["row"]]
        self.assertEqual(row.get("item_note"), warning, "the chronology was not saved with the proposal")
        return outcome

    def quiet(self, proc) -> dict:
        """A proposal written WITHOUT a warning: no finding, no saved note, nothing printed about dates."""
        outcome = self.outcome(proc)
        self.assertIn("dates", outcome, f"the result carries no dates: {outcome}")
        self.assertFalse(outcome["dates"].get("clearly_older"), f"a finding without clear evidence: {outcome}")
        self.assertIsNone(outcome.get("date_warning"), outcome)
        self.assertNotIn("WARNING", proc.stdout)
        row = {r["item_id"]: r for r in self.s.rows(str(self.named(PROJECT)))}[outcome["row"]]
        self.assertNotIn("item_note", row, "a note was saved without clear evidence")
        return outcome

    # -- 1: the early cue ------------------------------------------------------------------------
    def test_show_gives_the_date_rule_and_the_worksheet_before_a_proposal(self):
        from lib.project_check import DATE_RULE
        self.three()
        uid = self.file("april.md", APRIL)
        text = self.ok(self.s.project("decisions", PROJECT, "show")).stdout
        self.assertIn(DATE_RULE, text)
        self.assertIn(f"python3 vault/tools/tropo-project.py decisions {PROJECT} check --source <source-uid> --as "
                      f"{ACTOR}", text)
        self.assertNotIn(uid, text, "show has no selected source: its instruction names none")
        cue = self.show_json(PROJECT).get("date_rule")
        self.assertIsInstance(cue, dict, "show --json carries no date rule")
        self.assertEqual(cue.get("rule"), DATE_RULE)
        self.assertIn("worksheet", cue.get("instruction", ""))
        listing = subprocess.run([sys.executable, "-B", *cue["unchecked"].split()[1:]], cwd=self.root,
                                 capture_output=True, text=True, env=self.s.env(), timeout=600)
        self.assertEqual(listing.returncode, 0, listing.stdout + listing.stderr)
        self.assertIn(uid, listing.stdout, "the printed listing does not list the unchecked source")
        self.assertIn(uid, subprocess.run(
            [sys.executable, "-B", *cue["worksheet"].replace("<source-uid>", uid).split()[1:]], cwd=self.root,
            capture_output=True, text=True, env=self.s.env(), timeout=600).stdout)

    def test_CONTROL_show_for_a_project_with_no_list_is_as_before(self):
        proc = self.ok(self.s.project("decisions", PROJECT, "show"))
        self.assertIn(NOT_NAMED, proc.stdout)
        self.assertNotIn("Rule on dates", proc.stdout)

    # -- 2 and 3: the route Vela's run took, filing then show then propose, the worksheet never opened ---------------
    def test_an_older_stated_source_warns_and_saves_the_chronology_apart_from_the_reason(self):
        listed = self.three()
        uid = self.file("april.md", APRIL)
        self.ok(self.s.project("decisions", PROJECT, "show"))
        before = [dict(r) for r in self.s.rows(listed)]
        accepted = before[0]["item_accepted_at"]
        proc = self.propose(uid)
        outcome = self.warned(proc)
        self.assertEqual(outcome["dates"], {"source_date": "2026-04-02", "source_date_basis": "stated",
                                            "accepted_at": accepted, "clearly_older": True})
        for fact in (uid, "2026-04-02", "r1", accepted, self.fingerprint(uid)):
            self.assertIn(fact, outcome["date_warning"], f"the chronology does not name {fact}")
        rows = self.s.rows(listed)
        self.assertEqual(len(rows), 4, "the warning stopped or doubled the proposal")
        self.assertEqual(rows[:3], before, "the accepted decisions changed")
        self.assertEqual((rows[-1]["item_status"], rows[-1]["item_relates_to"]), ("proposed", "r1"))
        self.assertEqual(rows[-1].get("item_why"), "The Old Mill is closed", "the person's reason was changed")

    def test_the_owner_sees_the_chronology_on_show_text_and_json(self):
        self.three()
        uid = self.file("april.md", APRIL)
        note = self.warned(self.propose(uid))["date_warning"]
        rows = {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}
        self.assertEqual(rows["r4"].get("item_note"), note)
        self.assertNotIn("item_note", rows["r1"])
        text = self.ok(self.s.project("decisions", PROJECT, "show")).stdout
        self.assertIn(f"      item_note: {note}", text)

    def test_a_retry_shows_the_saved_warning_and_writes_one_proposal_and_one_message(self):
        listed = self.three()
        uid = self.file("april.md", APRIL)
        note = self.warned(self.propose(uid))["date_warning"]
        before = self.written()
        proc = self.propose(uid)
        again = self.outcome(proc)
        self.assertEqual(again["outcome"], "already proposed")
        self.assertEqual(again.get("date_warning"), note, "the repeat did not show the saved warning")
        self.assertIn("WARNING", proc.stdout)
        self.assertEqual(self.written(), before, "a repeat wrote something")
        self.assertEqual([r["item_status"] for r in self.s.rows(listed)].count("proposed"), 1)
        self.assertEqual(len(self.messages()), 1)

    def test_the_owner_message_stays_pointer_only(self):
        listed = self.three()
        uid = self.file("april.md", APRIL)
        outcome = self.warned(self.propose(uid))
        sent = self.messages()
        self.assertEqual(len(sent), 1)
        carried = json.dumps(sent[0])
        for fact in ("2026-04-02", NOTE_PREFIX, self.s.rows(listed)[0]["item_accepted_at"], "clearly older"):
            self.assertNotIn(fact, carried, f"the owner message carries {fact!r}")
        self.assertEqual(sent[0]["data"].get("row"), outcome["row"])

    def test_a_viewer_withheld_from_the_source_sees_no_note(self):
        """The source narrows after the proposal: an outsider who still reads the project and list sees the row
        withheld and no chronology, in text and JSON; a member of the source's audience sees it."""
        self.three()
        self.restricted()
        self.persons()
        uid = self.file("april.md", APRIL)
        self.audiences("ship", "ship", uid, "ship")
        code, out, err = self.main(self.INSIDE, *self.propose_args(uid)[2:])
        note = self.warned(subprocess.CompletedProcess([], code, out, err))["date_warning"]
        self.audiences("ship", "ship", uid, "private")
        code, out, err = self.main(self.OUTSIDE, "show", "--json")
        self.assertEqual(code, 0, err)
        row = {r["item_id"]: r for r in json.loads(out)["rows"]}["r4"]
        self.assertTrue(row.get("withheld"), row)
        self.assertNotIn("item_note", row)
        code, out, err = self.main(self.OUTSIDE, "show")
        self.assertEqual(code, 0, err)
        for leak in (NOTE_PREFIX, "2026-04-02", uid):
            self.assertNotIn(leak, out, f"a withheld viewer sees {leak!r}")
        code, out, err = self.main(self.INSIDE, "show", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual({r["item_id"]: r for r in json.loads(out)["rows"]}["r4"].get("item_note"), note)

    def test_the_checked_receipt_after_a_warned_proposal_is_the_ordinary_one(self):
        self.three()
        uid = self.file("april.md", APRIL)
        row = self.warned(self.propose(uid))["row"]
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        data = self.events(RECEIPT_TYPE)[0]["data"]
        self.assertEqual(set(data) - {"work"}, set(RECEIPT_KEYS))
        self.assertEqual((data["proposals"], data["notified"]), ([row], "owner"))
        self.assertEqual(self.pair_state(uid), ("checked", "checked"))

    # -- the controls: the warning stays attached to clear evidence -------------------------------------------------
    def test_CONTROL_a_newer_source_gives_no_warning(self):
        self.three()
        self.accepted_at("2026-03-01T10:00:00.000000Z")
        self.quiet(self.propose(self.file("april.md", APRIL)))

    def test_CONTROL_an_inferred_date_gives_no_warning(self):
        self.three()
        uid = self.file("2026-04-02-closure.md", CLOSURE)
        self.assertEqual((self.entry(uid).get("source_date"), self.entry(uid).get("source_date_basis")),
                         ("2026-04-02", "inferred"))
        self.assertEqual(self.quiet(self.propose(uid))["dates"]["source_date_basis"], "inferred")

    def test_CONTROL_an_unknown_date_gives_no_warning(self):
        self.three()
        self.assertEqual(self.quiet(self.propose(self.file("closure.md", CLOSURE)))["dates"]["source_date"], None)

    def test_an_offset_that_changes_the_order_is_kept(self):
        self.three()
        self.accepted_at("2026-06-01T10:00:00.000000Z")
        self.quiet(self.propose(self.file("later.md", _dated("2026-06-01T09:00:00-03:00"))))
        self.warned(self.propose(self.file("earlier.md", _dated("2026-06-01T11:30:00+02:00"))))

    def test_an_unstated_offset_with_an_ambiguous_order_gives_no_warning(self):
        self.three()
        self.accepted_at("2026-06-02T06:00:00.000000Z")
        self.quiet(self.propose(self.file("evening.md", _dated("2026-06-01T20:00"))))
        self.warned(self.propose(self.file("earlier.md", _dated("2026-05-31T20:00"))))

    def test_same_day_ambiguous_precision_gives_no_warning(self):
        self.three()
        self.accepted_at("2026-06-01T06:00:00.000000Z")
        self.quiet(self.propose(self.file("same.md", _dated("2026-06-01"))))
        self.quiet(self.propose(self.file("eve.md", _dated("2026-05-31"))))
        self.warned(self.propose(self.file("before.md", _dated("2026-05-30"))))

    def test_CONTROL_a_legacy_row_with_no_accepted_time_gives_no_warning(self):
        """Its creation date is no comparison evidence, though it is later than the source."""
        listed = self.three()
        self.accepted_at(None)
        self.assertGreater(self.s.rows(listed)[0]["item_added_date"], "2026-04-02")
        outcome = self.quiet(self.propose(self.file("april.md", APRIL)))
        self.assertIsNone(outcome["dates"]["accepted_at"])

    def test_CONTROL_a_source_whose_bytes_changed_after_filing_gives_no_warning(self):
        self.three()
        uid = self.file("april.md", APRIL)
        original = self.root / self.entry(uid)["original_path"]
        original.write_text(APRIL + "Signed, the office.\n", encoding="utf-8")
        outcome = self.quiet(self.propose(uid))
        self.assertEqual((outcome["dates"]["source_date"], outcome["dates"]["source_date_basis"]), (None, "unknown"),
                         "the recorded date of another version was reported as the cited version's")

    def _rewrite_date(self, path: Path, value: str) -> None:
        text = path.read_text(encoding="utf-8")
        text, n = re.subn(r"^source_date:.*$", f"source_date: '{value}'", text, count=1, flags=re.M)
        self.assertEqual(n, 1, f"no source_date line in {path}")
        path.write_text(text, encoding="utf-8")

    def test_CONTROL_a_malformed_or_disputed_stored_date_gives_no_warning(self):
        self.three()
        bad = self.file("bad.md", APRIL)
        for path in (governed_path_of(self.root, bad), self.root / self.entry(bad)["source_sidecar"]):
            self._rewrite_date(path, "2026-04-31")
        self.quiet(self.propose(bad))
        torn = self.file("torn.md", _dated("2026-04-03"))
        self._rewrite_date(self.root / self.entry(torn)["source_sidecar"], "2026-04-01")
        self.quiet(self.propose(torn))


def governed_path_of(root: Path, uid: str) -> Path:
    from lib import governed_path
    return Path(governed_path.resolve_governed_path(uid, root))


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# Step 4: accept and decline (AC7; AC8's decline half, inside DeclineAndTheOpenView as the release owner asked) and the
# end-to-end run (AC13). Added at the end of the module. Fixtures are this build's own: a Studio principal "maya", a
# second agent "clerk" who owns nothing, the closure notice and a second venue notice filed by `bring`.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

PRINCIPAL_UID, PRINCIPAL = "aaaa0000d0d1", "maya"
SECOND_HUMAN_UID = "aaaa0000d0d2"
CLERK_UID, CLERK = "aaaa0000d0c1", "clerk"
VENUE_UPDATE = CLOSURE.replace("Closure notice", "Venue update")
REASON = "The Old Mill reopens in February, before the workshop"

#: Appended after DECISION_PAUSES: the accept gesture can also be paused where it is about to take the list's lock (its
#: plan made, nothing written) and where it is about to answer the owner message (its rows written, holding the
#: proposal's once-lock).
ACCEPT_PAUSES = DECISION_PAUSES + '''

for _t_name in ("_list_lock", "_send_answer"):
    _t_pause_at(_t_name)
'''


class _Step4(_Interleaved, _Step3):
    """A project with three decisions (venue r1 owned by the researcher agent, attendance r2 by a person, lunch r3 by
    the agent), and proposals against the venue filed through the Studio's own `propose`."""

    def principal(self, uid: str = PRINCIPAL_UID, name: str = PRINCIPAL) -> None:
        """An active human principal: the Studio principal while it is the only one."""
        (self.root / "vault" / "files" / f"{uid}.md").write_text(
            f"---\nuid: '{uid}'\ntype: principal\ntitle: {name.title()}\nname: {name}\nowner: {ACTOR}\n"
            f"principal_class: human\nstatus: active\nstate: active\nextraction_scope: ship\nschema_version: 2\n---\n\n"
            "Principal.\n", encoding="utf-8")
        self.s.freshen([uid])

    def clerk(self) -> None:
        """A second agent of this Studio, who owns no decision and is not the principal."""
        (self.root / "agents" / CLERK).mkdir(parents=True, exist_ok=True)
        (self.root / "vault" / "agents" / f"{CLERK_UID}.md").write_text(
            f'---\nuid: "{CLERK_UID}"\ntype: agent\nagent: {CLERK}\nstatus: active\n---\n', encoding="utf-8")

    def proposed(self, name: str = "closure.md", body: str = CLOSURE) -> tuple:
        """(list, the proposal row's id) after one proposal against r1 from a new filed source."""
        listed = str(self.named(PROJECT)) if self.named(PROJECT) else self.three()
        outcome = self.last_json(self.ok(self.propose(self.file(name, body))))
        return listed, outcome["row"]

    def accept(self, row: str, actor: str | None = ACTOR) -> subprocess.CompletedProcess:
        return self.s.project("decisions", PROJECT, "accept", "--proposal", row, actor=actor)

    def decline(self, row: str, reason: str = REASON, actor: str | None = ACTOR) -> subprocess.CompletedProcess:
        return self.s.project("decisions", PROJECT, "decline", "--proposal", row, "--reason", reason, actor=actor)

    def by_id(self, listed: str) -> dict:
        return {row["item_id"]: row for row in self.s.rows(listed)}

    @staticmethod
    def seven(row: dict) -> str:
        return hashlib.sha256(json.dumps([row.get(key) for key in SEVEN], sort_keys=True).encode()).hexdigest()

    def unanswered(self) -> list:
        """The proposal messages the drain still reports as unanswered for the researcher (their recipient)."""
        from lib.project_inbox import _tool
        drain = _tool("tropo-check-events")
        return [event for event in drain.scan_unanswered_rr(ACTOR_UID, None, vault_root=self.root)
                if (event.get("data") or {}).get("kind") == "decision-proposal"]

    def replies(self) -> list:
        return [e for e in self.events("tropo.message.replied")
                if (e.get("data") or {}).get("kind") == "decision-proposal-answer"]

    def plant_accept_pauses(self) -> None:
        lib = self.s.tools / "lib" / "project_decisions.py"
        lib.write_text(lib.read_text(encoding="utf-8") + ACCEPT_PAUSES, encoding="utf-8")
        subprocess.run(["git", "add", "vault/tools"], cwd=self.root, check=True, capture_output=True)
        self.s.fx.studio.commit_sources("planted accept pauses")

    def accept_args(self, row: str) -> list:
        return ["decisions", PROJECT, "accept", "--proposal", row]


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC7
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class AcceptIsOneGesture(_Step4):
    """AC7: one verb, accept, for both kinds of proposal. A replacement proposal becomes accepted and the decision it
    names superseded, at one instant, or neither changes; a fault injected between the two changes leaves both rows as
    they were. A proposal that replaces nothing becomes accepted alone. An asserted actor who is neither the proposal's
    owner nor the Studio principal is refused. The target must still be accepted under the write lock; otherwise the
    gesture refuses without changing either row or closing the owner message. No supersede verb exists."""

    def test_the_owner_accepts_and_the_target_is_superseded_at_the_same_instant(self):
        listed, row = self.proposed()
        before = self.by_id(listed)
        outcome = self.last_json(self.ok(self.accept(row)))
        after = self.by_id(listed)
        self.assertEqual((outcome["outcome"], outcome["row"], outcome["superseded"], outcome["as"]),
                         ("accepted", row, "r1", "owner"), outcome)
        self.assertEqual((after[row]["item_status"], after["r1"]["item_status"]), ("accepted", "superseded"))
        self.assertRegex(after[row]["item_accepted_at"], STAMP)
        self.assertEqual(after[row]["item_accepted_at"], after["r1"]["item_superseded_at"],
                         "the proposal's start and the decision's end are not the same instant")
        self.assertEqual((outcome["item_accepted_at"], outcome["item_superseded_at"]),
                         (after[row]["item_accepted_at"],) * 2)
        # The decision keeps its words, owner, reason and start; the proposal keeps its words, owner and evidence.
        for key in ("item_text", "item_owner", "item_why", "item_accepted_at", "item_added_date"):
            self.assertEqual(after["r1"].get(key), before["r1"].get(key), key)
        for key in ("item_text", "item_owner", "item_relates_to", "item_evidence", "item_why"):
            self.assertEqual(after[row].get(key), before[row].get(key), key)
        self.assertEqual((after["r2"], after["r3"]), (before["r2"], before["r3"]), "an uninvolved row changed")
        shown = {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}
        self.assertEqual(shown["r1"]["in_force"], {"from": before["r1"]["item_accepted_at"],
                                                   "to": after[row]["item_accepted_at"]})
        self.assertEqual(shown[row]["in_force"], {"from": after[row]["item_accepted_at"], "to": "open"})

    def test_accepting_answers_the_owner_message_as_final(self):
        listed, row = self.proposed()
        self.assertEqual([e["data"]["row"] for e in self.unanswered()], [row], "fixture: the message was not sent")
        self.ok(self.accept(row))
        self.assertEqual(self.unanswered(), [], "the owner message still reads as unanswered after the supersede")
        replies = self.replies()
        self.assertEqual(len(replies), 1)
        self.assertEqual((replies[0]["data"]["outcome"], replies[0]["data"]["row"], replies[0]["data"]["final"]),
                         ("accepted", row, True))
        self.assertNotIn("Town Hall", json.dumps(replies[0]), "the answer carried the proposal's words")

    def test_a_proposal_settled_before_its_message_is_sent_gets_no_message(self):
        """The owner settles the row between propose's write and its send: nothing would ever answer that message."""
        self.three()
        uid = self.file("closure.md", CLOSURE)
        from lib import project_decisions
        from lib.project_inbox import _tool
        real, seen = project_decisions._notify_once, []

        def settled_first(root, viewer, recipient, outcome, **kw):
            seen.append(kw["row"])
            self.ok(self.accept(kw["row"]))
            return real(root, viewer, recipient, outcome, **kw)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(project_decisions, "_notify_once", settled_first), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = _tool("tropo-project").main(["--studio", str(self.root), "--as", ACTOR, *self.propose_args(uid)])
        self.assertEqual((len(seen), code), (1, 0), out.getvalue() + err.getvalue())
        self.assertEqual((self.messages(), self.unanswered()), ([], []))
        self.assertIn("no message was sent", out.getvalue())

    def test_a_fault_between_the_two_changes_leaves_both_rows_as_they_were(self):
        listed, row = self.proposed()
        data = self.s.data_path(listed)
        before = data.read_bytes()
        pd = self.pd()
        self.needs(pd, "accept", "_superseded")
        with mock.patch.object(pd, "_superseded", side_effect=RuntimeError("injected between the two changes")):
            with self.assertRaises(RuntimeError):
                pd.accept(self.root, PROJECT, proposal=row, actor=ACTOR, viewer=ACTOR_UID, asserted=ACTOR)
        statuses = [r["item_status"] for r in self.s.rows(listed)]
        self.assertEqual(data.read_bytes(), before, f"a fault between the changes left the list changed: {statuses}")
        self.assertEqual(statuses.count("accepted"), 3)
        self.assertEqual(self.replies(), [], "a failed acceptance answered the owner message")

    def test_a_proposal_that_replaces_nothing_is_accepted_alone(self):
        listed = self.three()
        evidence = {"source": "aaaa0000e0e1", "first_line": 1, "last_line": 2, "lines_sha256": "6" * 64,
                    "source_sha256": "7" * 64}
        self.plant(listed, self.s.rows(listed) + [
            {"item_id": "r4", "item_text": "Coffee is served at ten", "item_owner": ACTOR, "item_status": "proposed",
             "item_why": "The meeting notes ask for it", "item_evidence": evidence}])
        before = self.by_id(listed)
        outcome = self.last_json(self.ok(self.accept("r4")))
        after = self.by_id(listed)
        self.assertEqual((outcome["outcome"], outcome["superseded"], outcome["item_superseded_at"]),
                         ("accepted", None, None), outcome)
        self.assertEqual(after["r4"]["item_status"], "accepted")
        self.assertRegex(after["r4"]["item_accepted_at"], STAMP)
        self.assertEqual({k: after[k] for k in ("r1", "r2", "r3")}, {k: before[k] for k in ("r1", "r2", "r3")},
                         "accepting a new decision changed a decision in force")

    def test_a_wrong_actor_is_refused_and_nothing_is_written(self):
        listed, row = self.proposed()
        self.clerk()
        before = self.written()
        proc = self.accept(row, actor=CLERK)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"{CLERK} may not accept proposal {row}", proc.stderr)
        self.assertIn("Nothing was written", proc.stderr)
        self.assertEqual(self.written(), before, "a refused actor wrote something")

    def test_the_studio_principal_accepts_a_proposal_it_does_not_own(self):
        listed, row = self.proposed()
        self.principal()
        outcome = self.last_json(self.ok(self.accept(row, actor=PRINCIPAL)))
        self.assertEqual((outcome["outcome"], outcome["as"]), ("accepted", "principal"), outcome)
        self.assertEqual(self.by_id(listed)["r1"]["item_status"], "superseded")

    def test_CONTROL_with_two_human_principals_nobody_passes_as_the_principal(self):
        listed, row = self.proposed()
        self.principal()
        self.principal(SECOND_HUMAN_UID, "noor")
        before = self.written()
        proc = self.accept(row, actor=PRINCIPAL)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"{PRINCIPAL} may not accept proposal {row}", proc.stderr)
        self.assertEqual(self.written(), before)

    def test_the_actor_must_be_named(self):
        listed, row = self.proposed()
        self.principal()   # without --as the tool would fall back to this principal: the gesture asks for a name
        before = self.written()
        proc = self.accept(row, actor=None)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("accept needs --as", proc.stderr)
        self.assertEqual(self.written(), before)

    def test_accept_one_of_two_proposals_then_the_other_refuses_and_the_end_time_stays(self):
        """The spec's own evidence, in sequence."""
        listed, first = self.proposed()
        _listed, second = self.proposed("update.md", VENUE_UPDATE)
        self.ok(self.accept(first))
        ended = self.by_id(listed)["r1"]["item_superseded_at"]
        before = self.written()
        proc = self.accept(second)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"would replace decision r1, which is superseded now", proc.stderr)
        self.assertIn("owner message stays open", proc.stderr)
        self.assertEqual(self.written(), before, "a refused acceptance wrote something")
        rows = self.by_id(listed)
        self.assertEqual((rows[second]["item_status"], rows["r1"]["item_superseded_at"]), ("proposed", ended))
        self.assertEqual([e["data"]["row"] for e in self.unanswered()], [second],
                         "the refused proposal's message was closed, or the accepted one's was not")

    def test_two_accepts_on_one_target_overlapping_the_second_refuses(self):
        """Forced: the first accept is paused with its plan made and before the list's lock; the second accepts the
        other proposal on the same decision; the first then resumes and must find the decision superseded."""
        listed, first = self.proposed()
        _listed, second = self.proposed("update.md", VENUE_UPDATE)
        self.plant_accept_pauses()
        (code1, out1, err1), (code2, out2, err2) = self.interleave(
            self.accept_args(first), self.accept_args(second), "_list_lock")
        self.assertEqual(code2, 0, f"{out2}{err2}")
        self.assertNotEqual(code1, 0, f"the paused accept went through after the decision was superseded:\n{out1}")
        self.assertIn("which is superseded now", err1)
        rows = self.by_id(listed)
        self.assertEqual([rows[k]["item_status"] for k in ("r1", first, second)], ["superseded", "proposed", "accepted"])
        self.assertEqual(rows["r1"]["item_superseded_at"], rows[second]["item_accepted_at"],
                         "the decision's end time moved")
        self.assertEqual([r["item_status"] for r in rows.values()].count("accepted"), 3, "two venue decisions in force")

    def test_two_runs_of_one_accept_overlapping_change_the_rows_once_and_answer_once(self):
        """Forced: the first run has written the rows and is paused, holding the proposal's lock, just before it answers
        the owner message; a second run of the same accept finds the proposal accepted and the message still open."""
        listed, row = self.proposed()
        self.plant_accept_pauses()
        (code1, out1, err1), (code2, out2, err2) = self.interleave(
            self.accept_args(row), self.accept_args(row), "_send_answer")
        self.assertEqual((code1, code2), (0, 0), f"{out1}{err1}\n{out2}{err2}")
        outcomes = sorted(self.last_json(subprocess.CompletedProcess([], 0, out, ""))["outcome"] for out in (out1, out2))
        self.assertEqual(outcomes, ["accepted", "already accepted"])
        self.assertEqual(len(self.replies()), 1, "two runs of one accept answered its message twice")
        self.assertEqual(self.unanswered(), [])
        rows = self.by_id(listed)
        self.assertEqual((rows[row]["item_status"], rows["r1"]["item_status"]), ("accepted", "superseded"))

    def test_CONTROL_a_second_accept_with_nothing_left_to_do_is_refused(self):
        listed, row = self.proposed()
        self.ok(self.accept(row))
        before = self.written()
        proc = self.accept(row)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"{row} is accepted, not an open proposal", proc.stderr)
        self.assertEqual(self.written(), before)

    def test_a_declined_proposal_or_a_recorded_decision_cannot_be_accepted(self):
        listed, row = self.proposed()
        self.ok(self.decline(row))
        before = self.written()
        for target, status in ((row, "declined"), ("r2", "accepted")):
            proc = self.accept(target)
            self.assertNotEqual(proc.returncode, 0, proc.stdout)
            self.assertIn(f"{target} is {status}, not an open proposal", proc.stderr)
        self.assertEqual(self.written(), before)

    def test_a_failed_answer_says_the_rows_are_changed_and_the_same_command_answers_it(self):
        """A write that fails after the rows landed returns failure and says what IS saved; it never raises, and it is
        never REFUSED. Run again, the same accept changes no row and answers the message."""
        listed, row = self.proposed()
        pd = self.pd()
        self.needs(pd, "_send_answer")
        from lib.project_inbox import _tool
        tool = _tool("tropo-project")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(pd, "_send_answer", side_effect=OSError("disk full at /secret/path")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tool.main(["--studio", str(self.root), "--as", ACTOR, *self.accept_args(row)])
        self.assertEqual(code, 1, f"a lost answer was reported as done:\n{out.getvalue()}")
        self.assertNotIn("REFUSED", err.getvalue())
        self.assertNotIn("/secret/path", out.getvalue() + err.getvalue())
        outcome = json.loads(out.getvalue().strip().splitlines()[-1])
        self.assertEqual((outcome["outcome"], outcome["message"]), ("accepted", "not answered"), outcome)
        self.assertIn("NOT answered", outcome["said"])
        rows = self.by_id(listed)
        self.assertEqual((rows[row]["item_status"], rows["r1"]["item_status"]), ("accepted", "superseded"))
        self.assertEqual(self.replies(), [])
        data = self.s.data_path(listed).read_bytes()
        again = self.last_json(self.ok(self.accept(row)))
        self.assertEqual((again["outcome"], again["message"]), ("already accepted", "answered"), again)
        self.assertEqual(self.s.data_path(listed).read_bytes(), data, "the rerun changed a row")
        self.assertEqual((len(self.replies()), self.unanswered()), (1, []))

    def both_fail(self, argv: list, sender: str) -> tuple:
        """Argus A226's hold at 29e9725532: the owner message fails AND the board cannot render. (code, out, err)."""
        board = self.root / "projects" / "spring workshop" / "spring workshop-board.md"
        board.write_text("a board someone edited: the preserved markers are gone\n", encoding="utf-8")
        from lib.project_inbox import _tool
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(self.pd(), sender, side_effect=OSError("disk full")), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = _tool("tropo-project").main(["--studio", str(self.root), "--as", ACTOR, *argv])
        return code, out.getvalue(), err.getvalue()

    def test_a_lost_answer_and_a_failed_redraw_give_one_instruction_each(self):
        for verb, extra in (("decline", ["--reason", REASON]), ("accept", [])):  # a decline leaves r1 to target again
            with self.subTest(verb):
                listed, row = self.proposed(f"{verb}.md", CLOSURE + f"\nFor {verb}.\n")
                argv = ["decisions", PROJECT, verb, "--proposal", row, *extra]
                code, out, err = self.both_fail(argv, "_send_answer")
                self.assertEqual(code, 1, out + err)
                self.assertNotIn(f"Do not {verb}", out + err)
                self.assertIn("The board command only redraws; it does not answer the owner message.", err)
                self.assertIn(f"run the same {verb} command again: it changes no row.", err)
                saved = self.s.data_path(listed).read_bytes()
                (self.root / "projects" / "spring workshop" / "spring workshop-board.md").unlink()
                self.ok(self.s.project("board", PROJECT))
                self.assertEqual(len(self.unanswered()), 1, "premise: the redraw alone answers nothing")
                again = self.last_json(self.ok(self.s.project(*argv)))
                self.assertEqual((again["message"], self.unanswered()), ("answered", []), again)
                self.assertEqual(self.s.data_path(listed).read_bytes(), saved, "the rerun or the redraw changed a row")

    def test_an_unsent_proposal_message_and_a_failed_redraw_do_not_contradict(self):
        self.three()
        uid = self.file("closure.md", CLOSURE)
        code, out, err = self.both_fail(self.propose_args(uid), "_send_owner_message")
        self.assertEqual(code, 1, out + err)
        self.assertNotIn("Do not propose", out + err)
        self.assertIn("The board command only redraws; it does not send the owner message.", err)
        self.assertIn("run the same propose command again: it writes no second proposal.", err)

    def test_the_board_shows_the_acceptance_without_a_second_command(self):
        listed, row = self.proposed()
        outcome = self.last_json(self.ok(self.accept(row)))
        self.assertEqual(outcome.get("board"), "refreshed", outcome)
        board = (self.root / "projects" / "spring workshop" / "spring workshop-board.md").read_text(encoding="utf-8")
        self.assertIn(f"- {row} — The workshop is held at the Town Hall — owner {ACTOR}", board)
        self.assertIn("- r1 — superseded — The workshop is held at the Old Mill", board)

    def test_scope_only_the_named_projects_rows_change(self):
        """Mike's 7 December rule, as the spec's evidence sets it: a second project whose list uses the same row ids,
        and a draft Studio decision citing the first project. The principal accepts the local proposal: only the named
        project's list changes."""
        listed, row = self.proposed()
        for text in ("The festival is held in the park", "Entry is free", "Stalls close at six"):
            self.record(SIBLING, text, owner=ACTOR)
        other = str(self.named(SIBLING))
        self.plant(other, self.s.rows(other) + [
            {"item_id": row, "item_text": "The festival is held on the green", "item_owner": ACTOR,
             "item_status": "proposed", "item_relates_to": "r1", "item_why": "The park is booked"}])
        draft = self.root / "vault" / "files" / "aaaa0000d0e1.md"
        draft.write_text(
            f"---\nuid: 'aaaa0000d0e1'\ntype: decision\ntitle: \"Workshop venues across the Studio\"\nstatus: draft\n"
            f"state: active\nowner: {PRINCIPAL}\nrefs: ['{PROJECT}']\nschema_version: 2\n---\n\n"
            f"Adopt project {PROJECT}'s venue decision (list {listed}, row r1) for every workshop.\n", encoding="utf-8")
        self.principal()
        frozen = (self.s.data_path(other).read_bytes(), draft.read_bytes(), self.s.record_path(other).read_bytes())
        self.ok(self.accept(row, actor=PRINCIPAL))
        self.assertEqual((self.by_id(listed)[row]["item_status"], self.by_id(listed)["r1"]["item_status"]),
                         ("accepted", "superseded"))
        self.assertEqual((self.s.data_path(other).read_bytes(), draft.read_bytes(),
                          self.s.record_path(other).read_bytes()), frozen,
                         "accepting a project proposal changed another project's list or a Studio decision")

    def test_no_supersede_verb_is_built(self):
        listed, row = self.proposed()
        proc = self.s.project("decisions", PROJECT, "supersede", "--proposal", row)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("invalid choice", proc.stderr)
        self.assertEqual(self.by_id(listed)[row]["item_status"], "proposed")

    def test_a_controlled_clock_is_both_stamps_exactly(self):
        listed, row = self.proposed()
        pd = self.pd()
        self.needs(pd, "accept")
        moment = datetime(2026, 12, 9, 10, 30, 0, 123456, tzinfo=timezone.utc)
        with mock.patch.object(pd, "_utc_now", return_value=moment), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            pd.accept(self.root, PROJECT, proposal=row, actor=ACTOR, viewer=ACTOR_UID, asserted=ACTOR)
        rows = self.by_id(listed)
        self.assertEqual((rows[row]["item_accepted_at"], rows["r1"]["item_superseded_at"]),
                         ("2026-12-09T10:30:00.123456Z",) * 2)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC8, the decline half: inside AC8's own class, so its locked command covers the whole criterion
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class _DeclineCases:
    """AC8: declining sets the proposal to declined with its reason and leaves the accepted row's seven fields
    unchanged; the declined row then leaves the open view of the decisions list."""

    def test_decline_sets_declined_with_its_reason_and_the_accepted_row_is_unchanged(self):
        listed, row = self.proposed()
        before = self.by_id(listed)
        outcome = self.last_json(self.ok(self.decline(row)))
        after = self.by_id(listed)
        self.assertEqual((outcome["outcome"], outcome["row"], outcome["as"]), ("declined", row, "owner"), outcome)
        self.assertEqual((after[row]["item_status"], after[row].get("item_close_reason")), ("declined", REASON))
        self.assertEqual(self.seven(after["r1"]), self.seven(before["r1"]), "the accepted row's seven fields changed")
        self.assertEqual(after["r1"], before["r1"], "decline wrote the accepted row")
        self.assertEqual((after["r2"], after["r3"]), (before["r2"], before["r3"]))
        for key in ("item_text", "item_owner", "item_relates_to", "item_evidence", "item_why"):
            self.assertEqual(after[row].get(key), before[row].get(key), key)
        shown = {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}
        self.assertEqual(shown[row]["item_close_reason"], REASON)
        self.assertIsNone(shown[row]["in_force"], "a declined proposal was given an in-force period")
        self.assertIn(f"item_close_reason: {REASON}", self.ok(self.s.project("decisions", PROJECT, "show")).stdout)

    def test_a_declined_proposal_leaves_the_open_view_and_its_message_is_answered(self):
        listed, row = self.proposed()
        self.assertIn(row, self._open_ids(listed))
        self.ok(self.decline(row))
        self.assertEqual(self._open_ids(listed), ["r1", "r2", "r3"])
        self.assertEqual(self.unanswered(), [], "the owner message still reads as unanswered after the decline")
        self.assertEqual([r["data"]["outcome"] for r in self.replies()], ["declined"])
        self.assertNotIn(REASON, self.bus_text(), "the decline reason reached the shared event log")

    def test_an_empty_reason_is_refused_and_nothing_is_written(self):
        listed, row = self.proposed()
        before = self.written()
        proc = self.decline(row, reason="   ")
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("decline needs --reason", proc.stderr)
        self.assertEqual(self.written(), before)

    def test_a_wrong_actor_cannot_decline(self):
        listed, row = self.proposed()
        self.clerk()
        before = self.written()
        proc = self.decline(row, actor=CLERK)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"{CLERK} may not decline proposal {row}", proc.stderr)
        self.assertEqual(self.written(), before)

    def test_an_accepted_proposal_cannot_then_be_declined(self):
        listed, row = self.proposed()
        self.ok(self.accept(row))
        before = self.written()
        proc = self.decline(row)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(f"{row} is accepted, not an open proposal", proc.stderr)
        self.assertEqual(self.written(), before)

    def _withheld_reason(self) -> str:
        """A declined row citing a private source, in a public project and list; its reason repeats the source."""
        listed = self.three()
        self.restricted()
        self.scope(PROJECT, "ship")
        self.scope(listed, "ship")
        source = "aaaa0000c0c1"
        self.seed_source(source, PROJECT, scope="private", title="Confidential lease memo")
        self.plant(listed, self.s.rows(listed) + [
            {"item_id": "r4", "item_text": "Move the venue to the marina", "item_owner": ACTOR,
             "item_status": "declined", "item_relates_to": "r1", "item_why": "Per the lease memo",
             "item_close_reason": "The memo says the marina is booked until May",
             "item_evidence": {"source": source, "first_line": 1, "last_line": 2, "lines_sha256": "4" * 64,
                               "source_sha256": "5" * 64}}])
        return source

    def test_a_viewer_withheld_from_the_cited_source_sees_no_decline_reason(self):
        self._withheld_reason()
        for args in (("show",), ("show", "--json")):
            code, out, err = self.main(self.OUTSIDE, *args)
            self.assertEqual(code, 0, err)
            self.assertNotIn("marina is booked", out, f"{' '.join(args)} showed the reason to a withheld viewer")
        row = {r["item_id"]: r for r in json.loads(self.main(self.OUTSIDE, "show", "--json")[1])["rows"]}["r4"]
        self.assertNotIn("item_close_reason", row)

    def test_CONTROL_a_viewer_who_may_see_the_source_sees_the_decline_reason(self):
        self._withheld_reason()
        code, out, err = self.main(self.INSIDE, "show", "--json")
        self.assertEqual(code, 0, err)
        row = {r["item_id"]: r for r in json.loads(out)["rows"]}["r4"]
        self.assertEqual(row.get("item_close_reason"), "The memo says the marina is booked until May")


class DeclineAndTheOpenView(_DeclineCases, _Step4, DeclineAndTheOpenView):  # noqa: F811 - extended, as asked
    """AC8 whole: the view half above, and declining itself (release owner, evt_18a966e2925916eb_00002726)."""


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC13
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class EndToEndInAScratchStudio(_Step3):
    """AC13: in a scratch Studio built from the real tools, one run creates a project, records three decisions, files a
    Markdown source, proposes a change to one decision from it, closes the check, renders the board, supersedes as the
    owner and shows the list; each step's output is held to the criteria above. The run's transcript is printed on
    stdout (the builder keeps it beside the receipts)."""

    def test_one_run_from_a_new_project_to_a_superseded_decision(self):
        log = []

        def step(title: str, *args: str) -> subprocess.CompletedProcess:
            proc = self.s.project(*args)
            log.append(f"## {len(log) + 1}. {title}\n\n$ python3 vault/tools/tropo-project.py --as {ACTOR} "
                       + " ".join(f'"{a}"' if " " in a else a for a in args)
                       + f"\nexit {proc.returncode}\n--- stdout\n{proc.stdout.rstrip()}\n--- stderr\n"
                       + f"{proc.stderr.rstrip()}\n")
            return self.ok(proc)
        try:
            self._run(step)
        finally:
            sys.stdout.write("# AC13 transcript: one run in a scratch Studio built from the real tools\n\n"
                             + "\n".join(log))
            sys.stdout.flush()

    def _run(self, step) -> None:
        # 1. A project, born with its decision list (AC3).
        made = json.loads(step("create a project", "new", "Harvest supper").stdout)
        project, listed, home = made["project"], made["decision_list"], made["home"]
        self.assertEqual(self.s.front(project).get("decision_list"), listed)
        self.assertIn(project, _members(self.s.front(listed).get("member_of")))
        # 2. Three decisions recorded (AC4, AC22).
        for number, (text, owner) in enumerate((("The supper is held at the Old Mill", ACTOR),
                                                ("Seats are capped at forty", "mara"),
                                                ("The menu is vegetarian", ACTOR)), start=1):
            receipt = json.loads(step(f"record decision r{number}", "decisions", project, "record", "--text", text,
                                      "--owner", owner, "--why", "Agreed at the planning meeting").stdout)
            self.assertEqual((receipt["row"], receipt["item_status"]), (f"r{number}", "accepted"))
            self.assertRegex(receipt["item_accepted_at"], STAMP)
        decided = {row["item_id"]: dict(row) for row in self.s.rows(listed)}
        # 3. A Markdown source filed into the project.
        note = self.root / "notes" / "closure.md"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text(CLOSURE, encoding="utf-8")
        filed = step("file a Markdown source", "bring", project, "--named", "notes/closure.md")
        self.assertIn("moved: notes/closure.md", filed.stdout)
        source = str(_front(self.root / home / "01-inbox" / ".tropo-studio" / "closure.md.tropo.md")["uid"])
        # The worksheet lays the source beside the decisions and prints the close with the version's fingerprint.
        sheet = step("lay the source beside the decisions (read-only)", "decisions", project, "check", "--source", source)
        found = re.search(r"checked --source " + source + r" --fingerprint ([0-9a-f]{64})", sheet.stdout)
        self.assertIsNotNone(found, sheet.stdout)
        fingerprint = found.group(1)
        # 4. A change proposed to the venue decision from that source (AC5, AC10).
        proposed = self.last_json(step(
            "propose a change to r1 from the source", "decisions", project, "propose", "--replaces", "r1", "--text",
            "The supper is held at the Town Hall", "--source", source, "--first-line", "3", "--last-line", "4",
            "--why", "The Old Mill is closed for repairs"))
        row = proposed["row"]
        self.assertEqual((proposed["outcome"], proposed["relates_to"], proposed["notified"]), ("proposed", "r1", "owner"))
        self.assertEqual(set(proposed["evidence"]), EVIDENCE_KEYS)
        self.assertEqual(proposed["evidence"]["source_sha256"], fingerprint)
        self.assertEqual(self.seven(self.s.rows(listed)[0]), self.seven(decided["r1"]), "propose changed r1")
        self.assertEqual(len(self.messages()), 1)
        # 5. The check closed, with its receipt (AC9).
        closed = self.last_json(step("close the check", "decisions", project, "checked", "--source", source,
                                     "--fingerprint", fingerprint))["sources"][0]
        self.assertEqual(closed["outcome"], "checked", closed)
        self.assertEqual((closed["receipt"]["accepted_rows"], closed["receipt"]["proposals"],
                          closed["receipt"]["notified"]), (["r1", "r2", "r3"], [row], "owner"))
        self.assertEqual(len([e for e in self.events(RECEIPT_TYPE) if e["data"]["source"] == source]), 1)
        # 6. The board: the decision with its owner, the proposal under it as a pointer, no cited text (AC12).
        step("render the board", "board", project)
        board = (self.root / made["board"]["target"]).read_text(encoding="utf-8")
        self.assertIn(f"- r1 — The supper is held at the Old Mill — owner {ACTOR}", board)
        self.assertIn(f"  - proposal {row} — proposed by {ACTOR}", board)
        self.assertIn(f"`{source}` — lines 3-4", board)
        self.assertNotIn("closed for repairs in March", board, "the board quoted the cited lines")
        # 7. The owner supersedes the decision by accepting the proposal (AC7, AC10, AC22).
        accepted = self.last_json(step("supersede r1 as its owner", "decisions", project, "accept", "--proposal", row))
        self.assertEqual((accepted["outcome"], accepted["superseded"], accepted["as"], accepted["message"]),
                         ("accepted", "r1", "owner", "answered"))
        self.assertEqual(accepted["item_accepted_at"], accepted["item_superseded_at"])
        self.assertEqual([e for e in self.events("tropo.message.replied")
                          if (e.get("data") or {}).get("row") == row][0]["data"]["outcome"], "accepted")
        # 8. The list as shown afterwards (AC4, AC22).
        shown = {r["item_id"]: r for r in json.loads(step("show the list", "decisions", project, "show", "--json").stdout)["rows"]}
        instant = accepted["item_accepted_at"]
        self.assertEqual((shown["r1"]["item_status"], shown["r1"]["in_force"]),
                         ("superseded", {"from": decided["r1"]["item_accepted_at"], "to": instant}))
        self.assertEqual((shown[row]["item_status"], shown[row]["in_force"]), ("accepted", {"from": instant, "to": "open"}))
        self.assertEqual([shown[k]["item_status"] for k in ("r2", "r3")], ["accepted", "accepted"])
        for key in SEVEN:
            self.assertIn(key, shown["r1"])
        text = step("show the list as a person reads it", "decisions", project, "show").stdout
        self.assertIn(f"in force: {decided['r1']['item_accepted_at']} to {instant}", text)

    seven = staticmethod(_Step4.seven)


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# A person answers by name (Argus A226's hold on AC7, 8 December 2026). The Studio principal here is a founder minted
# by the real tool, which writes a title and a slug and no `name`; the decision's owner is a person with no record.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

class _ByName:
    FOUNDER = "Robin Ashe"

    def founder(self, name: str = "Robin Ashe") -> str:
        proc = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-mint-id.py"), "--founder", name],
                              cwd=self.root, capture_output=True, text=True, env=self.s.env(), timeout=600)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        humans = [front for front in (_front(p) for p in sorted((self.root / "vault" / "files").glob("*.md"))
                                      if "type: principal" in p.read_text(encoding="utf-8", errors="replace"))
                  if front.get("principal_class") == "human"]
        self.assertEqual([(bool(f.get("name")), bool(f.get("slug"))) for f in humans], [(False, True)],
                         "premise: one founder, with a slug and no name field")
        return str(humans[0]["uid"])

    def owned_by(self, owner: str = "Priya") -> tuple:
        self.three(venue_owner=owner)
        return self.proposed()

    def refused(self, proc, words: str, before: tuple) -> None:
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn(words, proc.stderr)
        self.assertEqual(self.written(), before, "a refused name wrote something")


class _PersonAcceptCases(_ByName):
    def test_a_person_with_no_record_accepts_their_own_proposal_by_name(self):
        self.founder()
        listed, row = self.owned_by("Priya")
        self.assertEqual(len(self.messages()), 1, "premise: the project's owner was told")
        outcome = self.last_json(self.ok(self.accept(row, actor="priya")))
        self.assertEqual((outcome["outcome"], outcome["as"], outcome["actor"]), ("accepted", "owner", "priya"), outcome)
        self.assertEqual(self.by_id(listed)["r1"]["item_status"], "superseded")
        self.assertEqual((outcome["message"], len(self.replies())), ("answered", 1), outcome)

    def test_the_minted_founder_accepts_by_name_as_the_principal(self):
        self.founder()
        listed, row = self.owned_by("Priya")
        outcome = self.last_json(self.ok(self.accept(row, actor="Robin Ashe")))
        self.assertEqual((outcome["outcome"], outcome["as"]), ("accepted", "principal"), outcome)
        self.assertEqual(self.by_id(listed)[row]["item_status"], "accepted")

    def test_a_founder_whose_name_has_an_accent_or_an_apostrophe_accepts_by_it(self):
        self.founder("Zoë O'Brien")
        listed, row = self.owned_by("Priya")
        outcome = self.last_json(self.ok(self.accept(row, actor="Zoë O'Brien")))
        self.assertEqual(outcome["as"], "principal", outcome)

    def test_a_name_is_the_owners_whatever_its_case_spaces_or_hyphens(self):
        listed, row = self.owned_by("Priya Shah")
        outcome = self.last_json(self.ok(self.accept(row, actor="priya-shah")))
        self.assertEqual((outcome["outcome"], outcome["as"]), ("accepted", "owner"), outcome)

    def test_a_name_that_is_neither_the_owners_nor_the_founders_is_refused(self):
        self.founder()
        listed, row = self.owned_by("Priya")
        before = self.written()
        for name in ("zed", "Robin", "Ashe", "Priya Shah", "Pri", "Robin Ashé"):
            with self.subTest(name):
                self.refused(self.accept(row, actor=name), f"{name} may not accept proposal {row}", before)

    def test_the_same_letters_broken_at_another_place_are_another_name(self):
        """Argus A226: a space and a hyphen are one separator, and the break is never erased."""
        self.founder("Anna Lee")
        listed, row = self.owned_by("Mary Jo")
        before = self.written()
        for name in ("Ann Alee", "AnnaLee", "Mar Yjo", "MaryJo"):
            with self.subTest(name):
                self.refused(self.accept(row, actor=name), f"{name} may not accept proposal {row}", before)

    def test_a_name_two_principals_share_is_refused_even_when_it_is_the_owners(self):
        """Argus A226: an ambiguous name never falls through to being taken as it was typed."""
        for uid in ("aaaa0000d0e1", "aaaa0000d0e2"):
            (self.root / "vault" / "files" / f"{uid}.md").write_text(
                f"---\nuid: '{uid}'\ntype: principal\ntitle: Priya\nslug: priya\nowner: {ACTOR}\n"
                "principal_class: human\nstatus: active\nstate: active\nextraction_scope: ship\n"
                "schema_version: 2\n---\n\nPrincipal.\n", encoding="utf-8")
        self.s.freshen(["aaaa0000d0e1", "aaaa0000d0e2"])
        listed, row = self.owned_by("Priya")
        before = self.written()
        self.refused(self.accept(row, actor="Priya"), "matches several principals", before)

    def test_CONTROL_the_other_verbs_still_refuse_a_name_with_no_record(self):
        self.founder()
        listed, row = self.owned_by("Priya")
        before = self.written()
        for argv in (["show"], ["record", "--text", "Doors open at nine", "--owner", "Priya"]):
            with self.subTest(argv[0]):
                self.refused(self.s.project("decisions", PROJECT, *argv, actor="Priya"), "does not resolve", before)

    def test_CONTROL_a_mistyped_uid_is_not_taken_for_a_name(self):
        listed, row = self.owned_by("aaaa0000ffff")
        before = self.written()
        self.refused(self.accept(row, actor="aaaa0000ffff"), "does not resolve", before)

    def test_an_owner_recorded_as_a_uid_is_never_matched_as_a_name(self):
        """Capitals or a stray separator do not turn a uid into a name that answers for it."""
        listed, row = self.owned_by("aaaa0000ffff")
        before = self.written()
        for typed in ("AAAA0000FFFF", "aaaa0000ffff_", "aaaa0000ffff-", "_aaaa0000ffff", "Aaaa0000ffff "):
            with self.subTest(typed):
                self.refused(self.accept(row, actor=typed), f"may not accept proposal {row}", before)

    def test_a_name_that_only_looks_like_the_founders_slug_is_refused(self):
        """The mint's slug for José Ruiz is jos-ruiz: Jos Ruiz is someone else."""
        self.founder("José Ruiz")
        listed, row = self.owned_by("Priya")
        before = self.written()
        for name in ("Jos Ruiz", "jos ruiz", "Jose Ruiz"):
            with self.subTest(name):
                self.refused(self.accept(row, actor=name), f"{name} may not accept proposal {row}", before)

    def test_the_placeholder_slug_is_nobodys_name(self):
        self.founder("李雷")
        listed, row = self.owned_by("Priya")
        before = self.written()
        self.refused(self.accept(row, actor="founder"), f"founder may not accept proposal {row}", before)
        outcome = self.last_json(self.ok(self.accept(row, actor="李雷")))
        self.assertEqual(outcome["as"], "principal", outcome)

    def test_a_studio_with_groups_takes_no_bare_name_even_where_everyone_may_read(self):
        listed, row = self.owned_by("Priya")
        self.restricted()
        for uid in (PROJECT, listed):
            path = self.s.record_path(uid)
            text, n = re.subn(r"^extraction_scope:.*$", "extraction_scope: ship",
                              path.read_text(encoding="utf-8"), count=1, flags=re.M)
            if not n:
                end = text.index("\n---", 3)
                text = text[:end] + "\nextraction_scope: ship" + text[end:]
            path.write_text(text, encoding="utf-8")
        before = self.written()
        code, out, err = self.main(self.OUTSIDE, "show")
        self.assertEqual(code, 0, "premise: a recorded caller in no group reads it: " + out + err)
        code, out, err = self.main("Priya", "accept", "--proposal", row)
        self.assertNotEqual(code, 0, out)
        self.assertIn("answers only in a Studio confirmed standalone", err)
        self.assertEqual(self.written(), before, "a bare name wrote something in a Studio with groups")

    def test_a_name_with_no_record_adds_no_access(self):
        listed, row = self.owned_by("Priya")
        self.restricted()
        before = self.written()
        code, out, err = self.main(self.INSIDE, "show")
        self.assertEqual(code, 0, "premise: a member of the group reads the project: " + out + err)
        code, out, err = self.main("Priya", "accept", "--proposal", row)
        self.assertNotEqual(code, 0, out)
        self.assertIn("answers only in a Studio confirmed standalone", err)
        self.assertEqual(self.written(), before, "a name with no membership wrote something")

    def test_a_lost_answer_is_finished_by_the_same_command_under_the_same_name(self):
        listed, row = self.owned_by("Priya")
        from lib.project_inbox import _tool
        out, err = io.StringIO(), io.StringIO()
        argv = ["decisions", PROJECT, "accept", "--proposal", row]
        with mock.patch.object(self.pd(), "_send_answer", side_effect=OSError("disk full")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = _tool("tropo-project").main(["--studio", str(self.root), "--as", "Priya", *argv])
        self.assertEqual(code, 1, out.getvalue() + err.getvalue())
        again = self.last_json(self.ok(self.s.project(*argv, actor="Priya")))
        self.assertEqual((again["outcome"], again["message"]), ("already accepted", "answered"), again)

    def test_the_board_command_printed_after_an_answer_by_name_runs(self):
        self.founder()
        listed, row = self.owned_by("Priya Shah")
        board = self.root / "projects" / "spring workshop" / "spring workshop-board.md"
        board.write_text("a board someone edited: the preserved markers are gone\n", encoding="utf-8")
        done = self.ok(self.accept(row, actor="Priya Shah"))
        printed = [line.strip() for line in done.stderr.splitlines()
                   if line.strip().startswith("python3 vault/tools/tropo-project.py")]
        self.assertEqual(len(printed), 1, done.stderr)
        board.unlink()
        argv = shlex.split(printed[0])[2:]
        again = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio",
                                str(self.root), *argv], cwd=self.root, capture_output=True, text=True,
                               env=self.s.env(), timeout=600)
        self.assertEqual(again.returncode, 0, printed[0] + "\n" + again.stdout + again.stderr)
        self.assertTrue(board.is_file(), "the printed command drew no board")


class _PersonDeclineCases(_ByName):
    def test_a_person_with_no_record_declines_their_own_proposal_by_name(self):
        listed, row = self.owned_by("Priya")
        kept = self.seven(self.by_id(listed)["r1"])
        outcome = self.last_json(self.ok(self.decline(row, actor="PRIYA")))
        self.assertEqual((outcome["outcome"], outcome["as"]), ("declined", "owner"), outcome)
        self.assertEqual((self.by_id(listed)[row]["item_status"], self.seven(self.by_id(listed)["r1"])),
                         ("declined", kept))

    def test_the_minted_founder_declines_by_slug_as_the_principal(self):
        self.founder()
        listed, row = self.owned_by("Priya")
        outcome = self.last_json(self.ok(self.decline(row, actor="robin-ashe")))
        self.assertEqual((outcome["outcome"], outcome["as"]), ("declined", "principal"), outcome)

    def test_an_unrelated_name_cannot_decline(self):
        self.founder()
        listed, row = self.owned_by("Priya")
        before = self.written()
        self.refused(self.decline(row, actor="zed"), f"zed may not decline proposal {row}", before)


class AcceptIsOneGesture(_PersonAcceptCases, AcceptIsOneGesture):  # noqa: F811 - extended, so AC7's command runs these
    pass


class DeclineAndTheOpenView(_PersonDeclineCases, DeclineAndTheOpenView):  # noqa: F811 - extended for AC8's command
    pass


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC21: a decisions list sends change events (Argus A226, ac21-decision-change-events.md)
# ─────────────────────────────────────────────────────────────────────────────────────────────────

ROW_CHANGED = "tropo.list.row_changed"
#: Exactly what a decisions-list change event carries (the ruling's list).
POINTER_KEYS = {"list", "row", "change_id", "changed_at", "status", "fields", "actor"}


#: Appended to a decisions Studio's lib/project_decisions.py: a decisions change's send touches LIST_TEST_EMIT_MARK and
#: sleeps LIST_TEST_EMIT_DELAY before it emits (its row written, its list lock released, its send lock held).
CHANGE_EMIT_TIMING = '''

import os as _t_os, time as _t_time
from pathlib import Path as _t_Path

_t_real_emit_change = _emit_change


def _emit_change(root, record):
    mark = _t_os.environ.get("LIST_TEST_EMIT_MARK")
    if mark:
        _t_Path(mark).write_text("emitting", encoding="utf-8")
    _t_time.sleep(float(_t_os.environ.get("LIST_TEST_EMIT_DELAY", "0")))
    return _t_real_emit_change(root, record)
'''


class _ChangeEvents(_Step4):
    """Helpers: the row-change events of one list, the Studio's own tropo-list run as an agent, and the planted faults
    and emit timing of the step-1 suite in this Studio's own copies."""

    def row_events(self, listed: str | None = None) -> list:
        return [e for e in self.events(ROW_CHANGED) if listed is None or (e.get("data") or {}).get("list") == listed]

    def lst(self, *args, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-list.py"), *args], cwd=self.root,
                              capture_output=True, text=True, env=dict(self.s.env(), **env), timeout=600)

    def start_lst(self, *args, **env: str) -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-B", str(self.s.tools / "tropo-list.py"), *args], cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=dict(self.s.env(), **env))

    def plant_faults(self, *, faults: bool = False, timing: bool = False) -> None:
        if faults:
            _plant_list_rows_faults(self.root)
        if timing:
            lib = self.s.tools / "lib" / "project_decisions.py"
            lib.write_text(lib.read_text(encoding="utf-8") + CHANGE_EMIT_TIMING, encoding="utf-8")
        subprocess.run(["git", "add", "vault/tools"], cwd=self.root, check=True, capture_output=True)
        self.s.fx.studio.commit_sources("planted faults and timing")

    def log(self, listed: str, row: str) -> list:
        return self.by_id(listed)[row].get("item_change_log") or []

    def slow_first(self, args, *, delay: float = 4.0):
        """Start `args` (tropo-list) with its emit slowed, and return (the process, a path that exists once it is
        inside the emit: its row written, its list lock released)."""
        import tempfile
        marks = Path(tempfile.mkdtemp(prefix="ac21-"))
        self.addCleanup(shutil.rmtree, marks, True)
        mark = marks / "emitting"
        proc = self.start_lst(*args, LIST_TEST_EMIT_DELAY=str(delay), LIST_TEST_EMIT_MARK=str(mark))
        deadline = time.monotonic() + 300
        while not mark.exists() and proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        if not mark.exists():
            out, err = proc.communicate(timeout=60)
            self.fail(f"the first writer never reached its emit: exit {proc.returncode}\n{out}\n{err}")
        return proc

    def done(self, proc) -> tuple:
        out, err = proc.communicate(timeout=600)
        return proc.returncode, out, err


class DecisionListsSendChangeEvents(_ChangeEvents):
    """AC21: a row write on a list of kind decisions sends one pointer-only change event, as a working list's does, and
    one change is sent once, never twice. Control: the same write on a plain list sends none."""

    # -- the named positive and its plain-list control ------------------------------------------------------------
    def test_a_decisions_list_row_write_sends_one_pointer_only_event(self):
        listed = self.three()
        self.assertEqual(len(self.row_events(listed)), 3, "three records, three change events")
        before = len(self.row_events(listed))
        self.ok(self.lst("set", listed, "r3", "--as", ACTOR, "--field", "item_text=Lunch is a hot buffet"))
        events = self.row_events(listed)
        self.assertEqual(len(events) - before, 1, "one row write, one change event")
        data = events[-1]["data"]
        self.assertEqual(set(data), POINTER_KEYS, data)
        record = self.log(listed, "r3")[-1]
        self.assertEqual((data["row"], data["status"], data["fields"], data["actor"], data["change_id"]),
                         ("r3", "accepted", ["item_text"], ACTOR, record["change_id"]))
        self.assertEqual(data["changed_at"], self.by_id(listed)["r3"]["item_changed_at"])

    def test_CONTROL_the_same_write_on_a_plain_list_sends_no_event(self):
        plain = self.new_list("plain list")
        self.ok(self.lst("add", plain, "--as", ACTOR, "--text", "Lunch is a cold buffet"))
        self.ok(self.lst("set", plain, "r1", "--as", ACTOR, "--field", "item_text=Lunch is a hot buffet"))
        self.assertEqual(self.row_events(plain), [], "a plain list sent a change event")
        self.assertNotIn("item_change_log", self.s.rows(plain)[0])

    def test_a_replacement_sends_two_events_one_for_each_row_it_changes(self):
        listed, row = self.proposed()
        before = len(self.row_events(listed))
        outcome = self.last_json(self.ok(self.accept(row)))
        new = self.row_events(listed)[before:]
        self.assertEqual(sorted((e["data"]["row"], e["data"]["status"]) for e in new),
                         sorted([(row, "accepted"), ("r1", "superseded")]), new)
        self.assertEqual({e["data"]["changed_at"] for e in new}, {outcome["item_accepted_at"]})
        self.assertEqual(sorted(outcome["change_events"]), sorted(e["id"] for e in new))

    def test_zero_new_events_on_a_repeat_proposal_or_a_reply_only_retry(self):
        listed, row = self.proposed()
        source = self.by_id(listed)[row]["item_evidence"]["source"]
        before = len(self.row_events(listed))
        self.ok(self.propose(source))                       # a repeat: no row, no event
        self.assertEqual(len(self.row_events(listed)), before, "a repeat proposal sent a change event")
        self.last_json(self.ok(self.accept(row)))
        after_accept = len(self.row_events(listed))
        self.assertEqual(after_accept - before, 2)
        # The answer to the owner message is lost (as if its write had failed): the retry only answers it.
        reply = self.replies()[-1]
        for stream in (self.root / "vault" / "events").rglob("*.jsonl"):
            lines = stream.read_text(encoding="utf-8").splitlines(keepends=True)
            kept = [line for line in lines if reply["id"] not in line]
            if len(kept) != len(lines):
                stream.write_text("".join(kept), encoding="utf-8")
        retry = self.last_json(self.ok(self.accept(row)))
        self.assertEqual(retry["outcome"], "already accepted", retry)
        self.assertEqual(len(self.row_events(listed)), after_accept, "a reply-only retry sent a change event")

    # -- what the bus may carry ----------------------------------------------------------------------------------
    def test_wording_evidence_and_reasons_stay_out_of_the_raw_event_bytes(self):
        self.record(PROJECT, "The coffee is fair trade", owner=ACTOR, why="The supplier asked us to")
        listed, row = self.proposed()
        self.ok(self.decline(row, reason=REASON))
        self.ok(self.lst("set", listed, "r1", "--as", ACTOR, "--field", "item_why=Booked in January"))
        stored = self.by_id(listed)
        evidence = stored[row]["item_evidence"]
        raw = "".join(json.dumps(e, sort_keys=True) for e in self.row_events(listed))
        self.assertGreaterEqual(len(self.row_events(listed)), 4)
        for secret in ("The coffee is fair trade", "The supplier asked us to", "The workshop is held at the Town Hall",
                       "The Old Mill is closed", REASON, "Booked in January", evidence["source"],
                       evidence["lines_sha256"], evidence["source_sha256"], "Town Hall", "Old Mill"):
            self.assertNotIn(secret, raw, f"a change event carries {secret!r}")
        for event in self.row_events(listed):
            self.assertEqual(set(event["data"]), POINTER_KEYS, event["data"])

    def test_a_decisions_list_in_no_project_accepts_changes_and_sends_their_events(self):
        """A list of kind decisions that no project names or holds: tropo-list's own gestures on it write, and each
        change sends its one pointer-only event (no audience check stands between a change and the log)."""
        loose = self.new_list("loose decisions", "--kind", "decisions")
        wrapper = self.s.record_path(loose)      # out of the inbox it was minted into: a member of nothing
        text, n = re.subn(r"^member_of:.*\n(?:[ \t]+-.*\n)*", "", wrapper.read_text(encoding="utf-8"), count=1,
                          flags=re.M)
        self.assertEqual(n, 1, "the minted list names no member_of to remove")
        wrapper.write_text(text, encoding="utf-8")
        self.s.freshen([loose])
        self.assertEqual(_members(self.s.front(loose).get("member_of")), [])
        self.assertIsNone(self.pd()._project_of(self.root, loose))
        self.ok(self.lst("add", loose, "--as", ACTOR, "--text", "Lunch is a cold buffet",
                         "--field", "item_status=accepted"))
        self.ok(self.lst("set", loose, "r1", "--as", ACTOR, "--field", "item_text=Lunch is a hot buffet"))
        self.assertEqual(self.s.rows(loose)[0]["item_text"], "Lunch is a hot buffet")
        events = self.row_events(loose)
        self.assertEqual([e["data"]["change_id"] for e in events],
                         [record["change_id"] for record in self.s.rows(loose)[0]["item_change_log"]])
        self.assertEqual([set(e["data"]) for e in events], [POINTER_KEYS, POINTER_KEYS])

    def test_a_private_projects_change_still_sends_its_pointer_only_event(self):
        """Restricted-reader privacy is off this release's bar (the release owner's ruling, 8 December): a change in a
        project and list only some readers may see still goes to the log, as pointers only."""
        listed = self.three()
        self.audiences("private", "private")
        before = len(self.row_events(listed))
        receipt = self.last_json(self.record(PROJECT, "Doors open at nine", owner=ACTOR))
        new = self.row_events(listed)[before:]
        self.assertEqual([e["id"] for e in new], receipt["change_events"])
        self.assertEqual(set(new[0]["data"]), POINTER_KEYS)
        self.assertNotIn("Doors open at nine", json.dumps(new))

    # -- one send per change ---------------------------------------------------------------------------------------
    def working(self, *, timing: bool = False, faults: bool = False) -> tuple:
        """(a working list's scratch Studio, its writers): the step-1 suite's working list of alice, in a Studio whose
        agents emit as themselves; a decisions Studio's fixture agent has no party uid to emit as."""
        import tempfile
        base = Path(tempfile.mkdtemp(prefix="ac21-working-")).resolve()
        self.addCleanup(shutil.rmtree, base, True)
        studio = lock_tests.SurrogateStudio(base)
        lock_tests.seed(studio.working_list())
        if timing:
            _plant_timing(studio.root)
        if faults:
            _plant_list_rows_faults(studio.root)
        return studio, lock_tests._Writers(studio.root, env=_clean_env())

    def test_a_working_list_change_re_sent_in_its_window_is_sent_once(self):
        """Task f015a0d57277's double send: the maker's re-send (set with no field) runs while the first writer is in
        its emit. Before the fix both sent the change; now the second finds the first's event and sends nothing."""
        import tempfile
        studio, writers = self.working(timing=True)
        mark = Path(tempfile.mkdtemp(prefix="ac21-mark-")) / "emitting"
        self.addCleanup(shutil.rmtree, mark.parent, True)
        first = lock_tests._Writers(studio.root, env=dict(_clean_env(), LIST_TEST_EMIT_DELAY="4",
                                                         LIST_TEST_EMIT_MARK=str(mark))).start(
            "set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=Book the Town Hall")
        deadline = time.monotonic() + 120
        while not mark.exists() and first.poll() is None and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(mark.exists(), "the first writer never reached its emit")
        code2, out2, err2 = writers.run("set", WORKING_LIST, "r1", "--as", "alice")
        code1, out1, err1 = lock_tests._Writers.finish([first])[0]
        self.assertEqual((code1, code2), (0, 0), f"{out1}{err1}\n{out2}{err2}")
        change = studio.rows()[0]["item_change_id"]
        sent = [e for e in studio.row_events() if e["data"]["change_id"] == change]
        self.assertEqual(len(sent), 1, f"one change, {len(sent)} events:\n{out1}\n{out2}")

    def test_CONTROL_a_working_list_change_whose_event_is_lost_is_still_re_sent_by_its_maker(self):
        studio, writers = self.working(faults=True)
        code, out, err = lock_tests._Writers(studio.root, env=dict(_clean_env(), LIST_TEST_AFTER_RENAME="kill")).run(
            "set", WORKING_LIST, "r1", "--as", "alice", "--field", "item_text=Book the Town Hall")
        self.assertNotEqual(code, 0, out + err)
        change = studio.rows()[0]["item_change_id"]
        self.assertEqual([e for e in studio.row_events() if e["data"]["change_id"] == change], [])
        code, out, err = writers.run("set", WORKING_LIST, "r1", "--as", "alice")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"re-sent change {change}", out)
        self.assertEqual(len([e for e in studio.row_events() if e["data"]["change_id"] == change]), 1)

    def test_same_row_contention_two_actors_each_change_sent_once_and_none_refused(self):
        """Two actors write one decision row: the second while the first is in its slowed emit. Both land, neither is
        refused, each change has exactly one event; a re-send in the window leaves the change to its sender."""
        self.clerk()
        listed = self.three()
        self.plant_faults(timing=True)
        before = len(self.row_events(listed))
        first = self.slow_first(("set", listed, "r3", "--as", ACTOR, "--field", "item_why=The caterer is booked"))
        started = time.monotonic()
        second = self.lst("set", listed, "r3", "--as", CLERK, "--field", "item_text=Lunch is a hot buffet")
        resend = self.lst("set", listed, "r3", "--as", ACTOR)
        first_change = self.log(listed, "r3")[-2]["change_id"]
        self.assertEqual(first.poll(), None, "the first writer was not still in its emit; the window was not tested")
        self.assertLess(time.monotonic() - started, 60)
        code, out, err = self.done(first)
        self.assertEqual((code, second.returncode, resend.returncode), (0, 0, 0),
                         f"{out}{err}\n{second.stdout}{second.stderr}\n{resend.stdout}{resend.stderr}")
        self.assertIn(f"change {first_change} is being sent now", resend.stdout)
        records = self.log(listed, "r3")
        self.assertEqual([r["actor"] for r in records[-2:]], [ACTOR, CLERK], records)
        new = self.row_events(listed)[before:]
        self.assertEqual(sorted(e["data"]["change_id"] for e in new), sorted(r["change_id"] for r in records[-2:]))
        row = self.by_id(listed)["r3"]
        self.assertEqual((row["item_text"], row["item_why"]), ("Lunch is a hot buffet", "The caterer is booked"))

    def test_an_interrupted_send_survives_a_later_write_and_its_maker_re_sends_it_once(self):
        self.clerk()
        listed = self.three()
        self.plant_faults(faults=True)
        killed = self.lst("set", listed, "r3", "--as", ACTOR, "--field", "item_text=Lunch is a hot buffet",
                          LIST_TEST_AFTER_RENAME="kill")
        self.assertNotEqual(killed.returncode, 0)
        lost = self.log(listed, "r3")[-1]
        self.assertIsNone(self.pd().find_change(self.root, lost["change_id"]))
        # A later write of the same row, by another actor, keeps the lost change's record.
        self.ok(self.lst("set", listed, "r3", "--as", CLERK, "--field", "item_why=Cheaper"))
        self.assertIn(lost, self.log(listed, "r3"), "a later write overwrote the change the bus still owes")
        refused = self.lst("set", listed, "r3", "--as", CLERK)
        self.assertEqual(refused.returncode, 3, refused.stdout + refused.stderr)
        self.assertIn(f"made by {ACTOR}", refused.stderr)
        self.assertIsNone(self.pd().find_change(self.root, lost["change_id"]))
        resend = self.ok(self.lst("set", listed, "r3", "--as", ACTOR))
        self.assertIn(f"re-sent change {lost['change_id']}", resend.stdout)
        sent = [e for e in self.row_events(listed) if e["data"]["change_id"] == lost["change_id"]]
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]["data"]["changed_at"], sent[0]["data"]["actor"], sent[0]["data"]["fields"]),
                         (lost["changed_at"], ACTOR, ["item_text"]), "the re-send changed the change's identity")
        again = self.ok(self.lst("set", listed, "r3", "--as", ACTOR))
        self.assertIn("already recorded", again.stdout)
        self.assertEqual(len([e for e in self.row_events(listed) if e["data"]["change_id"] == lost["change_id"]]), 1)

    def test_a_project_gesture_cut_off_before_its_send_is_finished_by_the_printed_command(self):
        listed, row = self.proposed()
        self.plant_faults(faults=True)
        before = len(self.row_events(listed))
        proc = self.s.project("decisions", PROJECT, "decline", "--proposal", row, "--reason", REASON)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(len(self.row_events(listed)), before + 1)
        env = dict(LIST_TEST_AFTER_RENAME="kill")
        killed = subprocess.run([sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio",
                                 str(self.root), "--as", ACTOR, "decisions", PROJECT, "record", "--text",
                                 "Doors open at nine", "--owner", ACTOR], cwd=self.root, capture_output=True,
                                text=True, env=dict(self.s.env(), **env), timeout=600)
        self.assertNotEqual(killed.returncode, 0)
        newest = max(self.by_id(listed), key=lambda r: int(r[1:]))
        lost = self.log(listed, newest)[-1]
        self.assertIsNone(self.pd().find_change(self.root, lost["change_id"]))
        self.ok(self.lst("set", listed, newest, "--as", ACTOR))
        sent = [e for e in self.row_events(listed) if e["data"]["change_id"] == lost["change_id"]]
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["source"], "/tools/tropo-project", "the re-send re-attributed the change")


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# AC11: a plain rewrite of an accepted decision warns, writes, and is journalled by the list's change events
# ─────────────────────────────────────────────────────────────────────────────────────────────────

class PlainRewriteWarnsAndIsJournalled(_ChangeEvents):
    """AC11: `tropo-list.py set` that changes the text of an accepted decision row prints a warning naming the row, still
    writes, and the rewrite is listed by reading the list's change events. Control: the same set on a row that is not
    an accepted decision prints no warning."""

    def test_a_plain_set_of_an_accepted_decisions_text_warns_writes_and_is_journalled(self):
        listed = self.three()
        proc = self.ok(self.lst("set", listed, "r1", "--as", ACTOR, "--field", "item_text=The workshop is at the barn"))
        self.assertIn(f"WARN: row r1 of decision list {listed} is an accepted decision", proc.stderr)
        self.assertEqual(proc.stderr.count("WARN: row r1"), 1, "the warning is printed once")
        self.assertEqual(self.by_id(listed)["r1"]["item_text"], "The workshop is at the barn", "the set did not write")
        rewrites = [e["data"] for e in self.row_events(listed)
                    if e["data"]["row"] == "r1" and "item_text" in e["data"]["fields"] and e["data"]["status"] == "accepted"
                    and e["data"]["change_id"] == self.by_id(listed)["r1"]["item_change_id"]]
        self.assertEqual(len(rewrites), 1, "the rewrite is not listed among the list's change events")
        self.assertEqual(rewrites[0]["actor"], ACTOR)
        history = self.pd().change_history(self.root, ACTOR_UID, listed)
        self.assertIn(rewrites[0]["change_id"], [entry["change_id"] for entry in history if entry["event"]])

    def test_a_plain_set_with_no_actor_writes_warns_and_reports_its_event_unrecorded(self):
        """Argus A227's hold: a plain set with no --as and no TROPO_AGENT wrote at the base, and still writes. Its
        warning prints; its event, which names who made the change, is reported NOT recorded, apart from the write,
        with the command that sends it, and that command sends it once under the change's original id and time."""
        listed = self.three()
        before = len(self.row_events(listed))
        proc = self.lst("set", listed, "r1", "--field", "item_text=Meeting now at the library")
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        self.assertIn(f"[DONE] set r1 on {listed}", proc.stdout)
        self.assertNotIn("REFUSED", proc.stdout + proc.stderr)
        self.assertIn(f"WARN: row r1 of decision list {listed} is an accepted decision", proc.stderr)
        self.assertIn("event NOT recorded: no actor", proc.stderr)
        self.assertEqual(self.by_id(listed)["r1"]["item_text"], "Meeting now at the library", "the set did not write")
        self.assertEqual(len(self.row_events(listed)), before, "an event went out naming no actor")
        record = self.log(listed, "r1")[-1]
        self.assertIsNone(record["actor"], record)
        resend = self.ok(self.lst("set", listed, "r1", "--as", ACTOR))
        self.assertIn(f"re-sent change {record['change_id']}", resend.stdout)
        sent = [e for e in self.row_events(listed) if e["data"]["change_id"] == record["change_id"]]
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]["data"]["actor"], sent[0]["data"]["changed_at"]), (ACTOR, record["changed_at"]))

    def test_CONTROL_the_same_set_on_a_row_that_is_not_an_accepted_decision_prints_no_warning(self):
        listed, row = self.proposed()
        proc = self.ok(self.lst("set", listed, row, "--as", ACTOR, "--field", "item_text=The workshop is at the barn"))
        self.assertNotIn("WARN: row", proc.stderr)
        self.assertNotIn("accepted decision", proc.stderr)
        self.assertEqual(self.by_id(listed)[row]["item_text"], "The workshop is at the barn")
        self.assertEqual(self.row_events(listed)[-1]["data"]["row"], row, "the set sent no change event")


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# Increment 2: AC19 and AC20, a new decision proposed from a filed source
# ─────────────────────────────────────────────────────────────────────────────────────────────────

#: A source with more than five lines: a six-line span of it can be cited, so only the five-line rule refuses it.
MINUTES = ("# Planning meeting\n\nPresent: the organisers.\nWe agreed lunch is served at one.\nThe caterer confirms "
           "on Friday.\nCoffee is served at ten.\nThe room opens at nine.\nNext meeting in two weeks.\n")


class ProposeANewDecision(_Step4):
    """AC19: a proposal with no row to replace writes one proposed row with no item_relates_to, owned by the name the
    proposer gives or else the project record's owner, with the same evidence object, owner message and receipt entry
    as any proposal; a span longer than five lines is refused for it, and taken with --replaces."""

    def test_a_named_owner_gets_one_row_with_no_relates_to_and_the_evidence_object(self):
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        before = {k: self.seven(v) for k, v in self.by_id(listed).items()}
        outcome = self.last_json(self.ok(self.propose_new(uid, first=4, last=4, owner="mara",
                                                          text="Lunch is served at one")))
        rows = self.by_id(listed)
        self.assertEqual(len(rows), 4)
        row = rows[outcome["row"]]
        self.assertEqual((row["item_status"], row["item_owner"], row["item_text"]),
                         ("proposed", "mara", "Lunch is served at one"))
        self.assertNotIn("item_relates_to", row, row)
        self.assertEqual(set(row["item_evidence"]), EVIDENCE_KEYS)
        self.assertEqual(row["item_evidence"], outcome["evidence"])
        cited = self.reader_cite(uid, 4, 4)
        self.assertEqual((row["item_evidence"]["lines_sha256"], row["item_evidence"]["source_sha256"]),
                         (cited["slice_sha256"], cited["source_hash"]), "the evidence is not the reader's")
        self.assertEqual(row["item_added_by"], ACTOR)
        self.assertIsNone(outcome["relates_to"])
        self.assertEqual({k: self.seven(rows[k]) for k in before}, before, "a decision in force was written")
        shown = {r["item_id"]: r for r in self.show_json(PROJECT)["rows"]}[outcome["row"]]
        self.assertIsNone(shown["item_relates_to"])
        # mara is a person; the project's owner is the researcher agent: one message, to the project's owner.
        self.assertEqual(outcome["notified"], "project-owner", outcome)
        sent = self.messages()
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]["data"]["row"], sent[0]["data"]["relates_to"], sent[0]["data"]["source"]),
                         (outcome["row"], None, uid))
        self.assertNotIn("Lunch is served at one", json.dumps(sent[0]), "the message quoted the proposal")

    def test_without_owner_the_project_records_owner_owns_it_and_is_told(self):
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        outcome = self.last_json(self.ok(self.propose_new(uid, first=6, last=6, text="Coffee is served at ten")))
        self.assertEqual(self.by_id(listed)[outcome["row"]]["item_owner"], self.s.front(PROJECT)["owner"])
        self.assertEqual(outcome["notified"], "owner", outcome)
        self.assertEqual([m["data"]["row"] for m in self.messages()], [outcome["row"]])

    def test_a_repeat_naming_another_owner_does_not_address_the_proposal_to_them(self):
        """Argus A227's hold on 8b94ffeb22: r4 is owned by mara, a person, under a person-owned project, so its message
        is undelivered. A repeat over an overlapping span with --owner researcher returns r4 unchanged and must not send
        researcher (who cannot accept it) a message as its owner: the repeat routes by the STORED owner and the
        project-owner fallback, so the message stays undelivered, and the different --owner is said, not applied."""
        listed = self.three()
        self.s.set_field(PROJECT, "owner", "mara")
        self.s.freshen([PROJECT])
        uid = self.file("minutes.md", MINUTES)
        first = self.last_json(self.ok(self.propose_new(uid, first=4, last=4, owner="mara")))
        self.assertEqual(first["notified"], "undelivered", first)
        before = self.by_id(listed)[first["row"]]
        proc = self.ok(self.propose_new(uid, first=4, last=5, owner=ACTOR))
        again = self.last_json(proc)
        self.assertEqual((again["outcome"], again["row"]), ("already proposed", first["row"]), proc.stdout)
        self.assertEqual(self.by_id(listed)[first["row"]], before, "a repeat changed the stored proposal")
        self.assertEqual(self.messages(), [], "a repeat addressed the proposal to the --owner it was given")
        self.assertIn(f"--owner {ACTOR}", proc.stdout)
        self.assertIn("owner mara", proc.stdout)
        self.assertEqual(again.get("item_owner"), "mara", again)

    def test_CONTROL_a_repeat_sends_no_second_message_and_keeps_the_stored_owner(self):
        """The once-only send is kept: a repeat of a proposal whose message was sent (to the project's owner, the
        fallback for mara) sends nothing more and changes no row."""
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        first = self.last_json(self.ok(self.propose_new(uid, first=4, last=4, owner="mara")))
        self.assertEqual(first["notified"], "project-owner", first)
        self.assertEqual(len(self.messages()), 1)
        again = self.last_json(self.ok(self.propose_new(uid, first=4, last=4)))
        self.assertEqual((again["outcome"], again["row"]), ("already proposed", first["row"]))
        self.assertEqual(len(self.messages()), 1, "a repeat sent a second message")
        self.assertEqual(self.by_id(listed)[first["row"]]["item_owner"], "mara")

    def test_the_receipt_lists_the_new_decision_like_any_proposal(self):
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        outcome = self.last_json(self.ok(self.propose_new(uid, first=4, last=4)))
        self.ok(self.checked(PROJECT, (uid, self.fingerprint(uid))))
        receipt = [e["data"] for e in self.events(RECEIPT_TYPE) if e["data"].get("source") == uid][-1]
        self.assertEqual(receipt["proposals"], [outcome["row"]])
        self.assertEqual(receipt["notified"], "owner")
        self.assertEqual(receipt["list"], listed)

    def test_a_six_line_span_is_refused_with_nothing_written(self):
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        before = self.written()
        proc = self.propose_new(uid, first=3, last=8)
        self.assertNotEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("at most 5 lines", proc.stderr)
        self.assertIn("Nothing was written", proc.stderr)
        self.assertEqual(self.written(), before, "a refused new decision wrote something")
        self.assertEqual(len(self.s.rows(listed)), 3)

    def test_CONTROL_the_same_six_line_span_with_replaces_is_taken(self):
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        outcome = self.last_json(self.ok(self.propose(uid, replaces="r3", first=3, last=8)))
        self.assertEqual((outcome["outcome"], outcome["relates_to"]), ("proposed", "r3"))
        self.assertEqual(len(self.s.rows(listed)), 4)

    def test_CONTROL_five_lines_are_taken(self):
        self.three()
        uid = self.file("minutes.md", MINUTES)
        self.assertEqual(self.last_json(self.ok(self.propose_new(uid, first=3, last=7)))["outcome"], "proposed")

    def test_accept_makes_the_new_decision_accepted_alone(self):
        listed = self.three()
        uid = self.file("minutes.md", MINUTES)
        row = self.last_json(self.ok(self.propose_new(uid, first=4, last=4)))["row"]
        before = self.by_id(listed)
        outcome = self.last_json(self.ok(self.accept(row)))
        after = self.by_id(listed)
        self.assertEqual((outcome["outcome"], outcome["superseded"]), ("accepted", None), outcome)
        self.assertEqual(after[row]["item_status"], "accepted")
        self.assertEqual({k: after[k] for k in ("r1", "r2", "r3")}, {k: before[k] for k in ("r1", "r2", "r3")})


class BoardGroupsProposedNewDecisions(_Step4):
    """AC20: the board lists proposed new decisions in their own group above the decisions in force, each with its
    owner, who proposed it and its pointer, and an accepted one moves into the decisions in force."""

    GROUP = "Proposed new decisions, each waiting for its owner to accept or decline it:"

    def board_text(self) -> str:
        return BoardShowsPointersNotQuotes.board_text(self)

    def section(self, text: str) -> list:
        return BoardShowsPointersNotQuotes.section(self, text)

    def test_a_new_proposal_has_its_own_group_above_the_decisions_in_force(self):
        self.three()
        uid = self.file("minutes.md", MINUTES)
        row = self.last_json(self.ok(self.propose_new(uid, first=4, last=4, owner="mara",
                                                      text="Lunch is served at one")))["row"]
        board = self.board_text()
        section = self.section(board)
        self.assertIn(self.GROUP, section, "\n".join(section))
        start = section.index(self.GROUP)
        in_force = next(i for i, line in enumerate(section) if line.startswith("Decisions in force"))
        self.assertLess(start, in_force, "the group is not above the decisions in force")
        lines = [line for line in section[start + 1:in_force] if line.startswith("- ")]
        self.assertEqual(len(lines), 1, lines)
        line = lines[0]
        for words in (f"proposal {row}", "owner mara", f"proposed by {ACTOR}", f"`{uid}`", "lines 4-4",
                      self.reader_cite(uid, 4, 4)["slice_sha256"], "waiting for mara"):
            self.assertIn(words, line)
        self.assertNotIn("Lunch is served at one", board, "the board quoted the proposed text")
        self.assertNotIn("We agreed lunch", board, "the board quoted the source")
        self.assertNotIn("under no decision in force", board, "the new decision was listed as a stray proposal")

    def test_an_accepted_new_decision_moves_into_the_decisions_in_force(self):
        self.three()
        uid = self.file("minutes.md", MINUTES)
        row = self.last_json(self.ok(self.propose_new(uid, first=4, last=4, text="Lunch is served at one")))["row"]
        self.ok(self.accept(row))
        section = self.section(self.board_text())
        self.assertNotIn(self.GROUP, section)
        in_force = section.index(next(line for line in section if line.startswith("Decisions in force")))
        self.assertIn(f"- {row} — Lunch is served at one — owner {ACTOR}",
                      "\n".join(section[in_force:]))

    def test_CONTROL_a_project_with_no_new_proposal_prints_no_such_group(self):
        self.three()
        self.ok(self.propose(self.file("closure.md", CLOSURE)))
        board = self.board_text()
        self.assertIn("proposal r4", board)
        self.assertNotIn("Proposed new decisions", board)


if __name__ == "__main__":
    unittest.main()
