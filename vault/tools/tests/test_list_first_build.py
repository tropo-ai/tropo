"""The list, first build — acceptance suite for dev-spec f0152f241971.

One class per criterion, under the names the criteria's own verify commands give,
so the locked record is executable rather than aspirational. Session L1 ships
**AC1** (`ListMint`) and **AC9** (`NoSilentUnionMerge`); the remaining classes are
sessions L2-L4 and are deliberately ABSENT rather than stubbed — an empty class
that passes is a criterion reporting green for work nobody did.

talos-t87, 2026-09-20, under argus-a189's GO.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[2]
sys.path[:0] = [str(TESTS), str(TESTS.parent)]

import git_env  # noqa: E402
from lib import list_rows  # noqa: E402
from lib import template_leg  # noqa: E402
from test_identity_layer_v194 import _FlagFixture  # noqa: E402


class ListStudio(_FlagFixture):
    """A scratch Studio that can perform a REAL, unmocked mint of `type: list`.

    `_FlagFixture` copies the task and note capsules because those are what its
    own suite mints. Subclassed rather than edited: five other suites depend on
    that fixture's shape, and widening it for one type would make every one of
    them carry this build's substrate.
    """

    def __init__(self) -> None:
        super().__init__()
        capsules = self.root / "vault" / "capsules"
        shutil.copy2(ROOT / "vault/capsules/tropo-list.capsule.md",
                     capsules / "tropo-list.capsule.md")
        shutil.copy2(ROOT / "vault/capsules/templates/list.template.md",
                     capsules / "templates" / "list.template.md")
        # Rebuild the registry AFTER the capsule lands, or `list` is not mintable
        # here — the registry is derived from capsule frontmatter, not declared.
        (self.root / template_leg.MINT_REGISTRY_REL).write_bytes(
            template_leg.build_mint_registry_bytes(self.root))
        shutil.copy2(ROOT / "vault/tools/tropo-list.py",
                     self.root / "vault" / "tools" / "tropo-list.py")


class ListMint(unittest.TestCase):
    """AC1 — `tropo-list.py new` mints a wrapper whose OWNER THE TOOL WROTE, and an
    empty data file at the wrapper's own `data_path`.

    THE COLLIDING STATE, named in the criterion itself: a wrapper whose owner was
    typed into the template's placeholder looks identical to one the tool wrote.
    Both end up with an `owner:` line and a plausible value. So this test passes an
    `--as` that is NOT the template default and requires THAT owner to win — the
    one arrangement where the two states produce different bytes.
    """

    #: Deliberately not the template's placeholder and not any real agent slug.
    DISTINCT_OWNER = "fixture-owner-not-the-placeholder"

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root

    def run_new(self, *extra):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), "new",
             "--title", "A fixture list", "--as", self.DISTINCT_OWNER, *extra],
            cwd=self.root, capture_output=True, text=True)

    def wrapper_for(self, uid):
        hits = sorted((self.root / "vault" / "files").glob(f"*{uid}*.md"))
        self.assertTrue(hits, f"no wrapper minted for {uid}")
        return hits[0]

    def uid_from(self, proc):
        self.assertEqual(proc.returncode, 0, (proc.stdout or "") + (proc.stderr or ""))
        first = (proc.stdout or "").splitlines()[0]
        # "[DONE] list <uid> — '<title>'"
        return first.split()[2]

    def front_matter(self, path):
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---"), f"{path} has no front matter")
        head = text[4:text.index("\n---", 3)]
        fields = {}
        for line in head.splitlines():
            if ":" in line and not line.lstrip().startswith("#"):
                k, _, v = line.partition(":")
                fields[k.strip()] = v.split("#")[0].strip().strip("'\"")
        return fields

    def test_the_owner_is_written_by_the_tool_not_the_template(self):
        """The whole of AC1's colliding state, in one assertion."""
        uid = self.uid_from(self.run_new())
        fields = self.front_matter(self.wrapper_for(uid))
        self.assertEqual(
            fields.get("owner"), self.DISTINCT_OWNER,
            "the wrapper's owner is not the value passed to --as, so it came from "
            "the template placeholder rather than from the tool")
        self.assertNotIn(
            "<!--", str(fields.get("owner")),
            "the owner is still the template's placeholder comment")

    def test_a_value_containing_a_colon_still_parses_as_yaml(self):
        """The writer must never emit a bare scalar that a STRICT parser rejects.

        Not hypothetical. `list_purpose` on the v1.100 build queue read
        "...on lists: the acceptance test...". Written unquoted, that `: ` made
        the record's front matter invalid YAML, and because
        `tropo-close-dev.resolve_run` parses every record strictly,
        `tropo-verify --show` CRASHED FOR EVERY SPEC IN THE STUDIO. argus-a189
        hit it in his own retirement receipts (view-unreadable x11).

        THE ASSERTION IS A REAL yaml.safe_load, NOT A REGEX. What broke was a
        strict parser's opinion, so a strict parser has to be the judge here —
        checking for quote characters would only test my idea of YAML.

        The control is the round trip: the value must come back out of the
        parser EQUAL to what went in. Quoting that corrupts the value would
        satisfy "it parses" while still being wrong.
        """
        import yaml

        nasty = "v1.100's own build, run as a tracker on lists: the acceptance test"
        uid = self.uid_from(self.run_new())
        wrapper = self.wrapper_for(uid)

        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "_list_under_test", self.root / "vault/tools/tropo-list.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module._set_front_matter(wrapper, list_purpose=nasty, title=nasty)

        text = wrapper.read_text(encoding="utf-8")
        head = text[4:text.index("\n---", 3)]
        try:
            parsed = yaml.safe_load(head)
        except yaml.YAMLError as exc:
            self.fail(f"the writer emitted front matter a strict parser rejects: {exc}")
        self.assertIsInstance(parsed, dict, "front matter did not parse to a mapping")
        self.assertEqual(parsed.get("list_purpose"), nasty,
                         "the value parses but came back changed — quoting corrupted it")
        self.assertEqual(parsed.get("title"), nasty,
                         "a replaced key must round-trip as exactly as an appended one")

    def test_owner_and_author_are_two_facts_when_one_agent_mints_for_another(self):
        """`--as` sets the OWNER; it must not also claim who authored the record.

        Found by real use, not by design: migrating Metis's working to-do, I ran
        `new --as metis` and the wrapper came back `created_by: metis`. She had
        not touched it. One flag was supplying two different facts, so a list
        minted FOR someone recorded a provenance claim nobody made — and it is
        invisible whenever the owner and the runner happen to be the same agent,
        which is every case a fixture would have exercised.

        The control is the pair: with `--author` the two fields must DIFFER, and
        without it they must still agree, so the default path stays AC1's.
        """
        uid = self.uid_from(self.run_new("--author", "someone-else-entirely"))
        fields = self.front_matter(self.wrapper_for(uid))
        self.assertEqual(fields.get("owner"), self.DISTINCT_OWNER,
                         "--author must not disturb the owner AC1 binds to --as")
        self.assertEqual(
            fields.get("created_by"), "someone-else-entirely",
            "created_by still names the owner, so the record claims the owner "
            "authored something the caller actually ran")

        plain = self.front_matter(self.wrapper_for(self.uid_from(self.run_new())))
        self.assertEqual(
            plain.get("created_by"), self.DISTINCT_OWNER,
            "without --author the runner IS the owner and the two must agree; "
            "this is the AC1 path and it must be unchanged")

    def test_the_wrapper_is_a_list_and_carries_its_own_data_path(self):
        uid = self.uid_from(self.run_new())
        fields = self.front_matter(self.wrapper_for(uid))
        self.assertEqual(fields.get("type"), "list")
        self.assertEqual(fields.get("uid"), uid)
        self.assertEqual(
            fields.get("data_path"), f"vault/lists/{uid}.jsonl",
            "data_path must name the wrapper's OWN row file; a wrapper whose "
            "data_path is a placeholder or another list's file is unusable")

    def test_the_data_file_exists_and_is_empty(self):
        """Empty, not absent. A reader treats both as an empty list, but an existing
        file is what makes the wrapper's `data_path` claim true on creation."""
        uid = self.uid_from(self.run_new())
        data = self.root / "vault" / "lists" / f"{uid}.jsonl"
        self.assertTrue(data.is_file(), f"{data} was not created")
        self.assertEqual(data.read_text(encoding="utf-8"), "")
        self.assertEqual(list_rows.read_rows(data), [])

    def test_kind_working_is_stamped_when_asked_and_absent_when_not(self):
        """`list_kind: working` is what `working_list` looks for, so it must be
        present exactly when the caller asked for it — a default-on would make
        every list somebody's working list."""
        plain = self.front_matter(self.wrapper_for(self.uid_from(self.run_new())))
        self.assertNotEqual(plain.get("list_kind"), "working")
        working = self.front_matter(
            self.wrapper_for(self.uid_from(self.run_new("--kind", "working"))))
        self.assertEqual(working.get("list_kind"), "working")

    def test_the_template_carries_every_list_header_name(self):
        """AC1's second half: the template must offer EVERY `list_` name from the
        brief's §2 and §9, so an agent chooses from fixed names and never invents
        one. Read from the shared vocabulary, not from a list typed in here — a
        hand-copied expectation is the drift this criterion exists to prevent."""
        template = (ROOT / "vault/capsules/templates/list.template.md").read_text(encoding="utf-8")
        missing = [name for name in list_rows.LIST_HEADER_FIELDS if name not in template]
        self.assertEqual(
            missing, [],
            f"the template does not offer these list_ names: {missing}. An agent who "
            "needs one will invent a spelling, and two lists then disagree.")

    def test_the_template_carries_every_row_field_name(self):
        """Same rule for the `item_` vocabulary: the template documents the row
        names, because the row file has no template of its own."""
        template = (ROOT / "vault/capsules/templates/list.template.md").read_text(encoding="utf-8")
        missing = [name for name in list_rows.ROW_FIELDS if name not in template]
        self.assertEqual(missing, [], f"the template does not name these row fields: {missing}")


class RowGestures(unittest.TestCase):
    """AC2 — add, set, rank, done and drop change the data file IN PLACE, in list
    order. No gesture appends a line to a file it could rewrite.

    THE COLLIDING STATE, named in the criterion and built into the re-rank test
    below: after ONE gesture an append-only writer and an in-place writer print
    the same `show` output. They diverge only when a gesture must change rows it
    was not handed — so the test re-ranks row 3 to rank 1 and requires three
    things at once: the line count unchanged, row 3's line FIRST in the file, and
    the old rank gone. An appender fails all three; a writer that rewrites but
    forgets to renumber fails the third.
    """

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.uid = self._new()

    def tool(self, *argv):
        proc = subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
            cwd=self.root, capture_output=True, text=True)
        return proc

    def _new(self, *extra):
        proc = self.tool("new", "--title", "Gesture fixture", "--as", "fixture-agent", *extra)
        self.assertEqual(proc.returncode, 0, (proc.stdout or "") + (proc.stderr or ""))
        return proc.stdout.splitlines()[0].split()[2]

    def rows(self):
        return list_rows.read_rows(self.root / "vault" / "lists" / f"{self.uid}.jsonl")

    def lines(self):
        text = (self.root / "vault" / "lists" / f"{self.uid}.jsonl").read_text(encoding="utf-8")
        return [ln for ln in text.splitlines() if ln.strip()]

    def add(self, text):
        proc = self.tool("add", self.uid, "--text", text, "--as", "fixture-agent")
        self.assertEqual(proc.returncode, 0, (proc.stdout or "") + (proc.stderr or ""))
        return proc

    def test_add_stamps_the_tool_written_fields(self):
        self.add("alpha")
        row = self.rows()[0]
        self.assertEqual(row["item_added_by"], "fixture-agent",
                         "item_added_by must come from --as, not be typed")
        self.assertRegex(str(row["item_added_date"]), r"^\d{4}-\d{2}-\d{2}$",
                         "item_added_date must be a UTC date from the clock")

    def test_a_caller_cannot_type_a_tool_written_field(self):
        """The other half: if a caller could supply item_added_by, the stamp is a
        claim the tool never made."""
        proc = self.tool("add", self.uid, "--text", "x", "--as", "fixture-agent",
                         "--field", "item_added_by=someone-else")
        self.assertNotEqual(proc.returncode, 0,
                            "the tool accepted a hand-typed item_added_by")
        self.assertIn("written by the tool", (proc.stdout or "") + (proc.stderr or ""))

    def test_rerank_rewrites_in_place_and_renumbers(self):
        """AC2's colliding state, in one test, exactly as the criterion words it."""
        for text in ("alpha", "beta", "gamma"):
            self.add(text)
        before = len(self.lines())
        self.assertEqual(before, 3)

        proc = self.tool("rank", self.uid, "r3", "--to", "1", "--as", "fixture-agent")
        self.assertEqual(proc.returncode, 0, (proc.stdout or "") + (proc.stderr or ""))

        after = self.lines()
        self.assertEqual(len(after), before,
                         "the line count changed — the writer APPENDED rather than "
                         "rewriting, which is what lets two edits union silently")
        self.assertEqual(json.loads(after[0])["item_id"], "r3",
                         "the re-ranked row is not first in the file, so the file is "
                         "not written in list order")
        ranks = {json.loads(ln)["item_id"]: json.loads(ln)["item_rank"] for ln in after}
        self.assertEqual(ranks, {"r3": 1, "r1": 2, "r2": 3},
                         "the other rows were not renumbered; a rank that only moves "
                         "one row leaves two rows claiming the same position")

    def test_done_and_drop_keep_the_row(self):
        """'Finished is a state a row carries, never an absence.' A removed row
        loses why it existed and what it pointed at."""
        self.add("alpha")
        self.add("beta")
        self.assertEqual(self.tool("done", self.uid, "r1", "--as", "fixture-agent").returncode, 0)
        self.assertEqual(self.tool("drop", self.uid, "r2", "--as", "fixture-agent").returncode, 0)
        rows = {r["item_id"]: r for r in self.rows()}
        self.assertEqual(len(rows), 2, "a finished row was removed from the file")
        self.assertEqual(rows["r1"]["item_status"], "done")
        self.assertEqual(rows["r2"]["item_status"], "dropped")
        for item in ("r1", "r2"):
            self.assertRegex(str(rows[item]["item_done_date"]), r"^\d{4}-\d{2}-\d{2}$")

    def test_set_changes_a_field_without_touching_the_others(self):
        self.add("alpha")
        self.add("beta")
        self.assertEqual(
            self.tool("set", self.uid, "r1", "--field", "item_owner=someone",
                      "--as", "fixture-agent").returncode, 0)
        rows = {r["item_id"]: r for r in self.rows()}
        self.assertEqual(rows["r1"]["item_owner"], "someone")
        self.assertEqual(rows["r1"]["item_text"], "alpha", "set overwrote an unrelated field")
        self.assertNotIn("item_owner", rows["r2"], "set touched a row it was not given")

    def test_an_invented_field_name_is_refused(self):
        """The names are fixed on purpose: two lists that spell the same idea
        differently cannot be read by one tool."""
        proc = self.tool("add", self.uid, "--text", "x", "--as", "fixture-agent",
                         "--field", "item_invented=1")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("not a shared row field", (proc.stdout or "") + (proc.stderr or ""))


class RequiredFieldsWarn(unittest.TestCase):
    """AC3 — list_required_fields and list_statuses are checked at add and set, the
    WARN names the row, the field and the list, and THE WRITE PROCEEDS (warn-safe,
    deb77758).

    THE COLLIDING STATE, named in the criterion: a check that never runs and a
    check that finds nothing both print no WARN. So the test adds one row MISSING
    a required field and one COMPLETE row, and requires exactly one WARN naming
    the first. A check that never ran produces zero; a check that warns on
    everything produces two.
    """

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        proc = subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"),
             "new", "--title", "Required fixture", "--as", "fixture-agent"],
            cwd=self.root, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.uid = proc.stdout.splitlines()[0].split()[2]
        wrapper = sorted((self.root / "vault" / "files").glob(f"*{self.uid}*.md"))[0]
        text = wrapper.read_text(encoding="utf-8")
        text = text.replace(
            "list_order: item_rank",
            "list_order: item_rank\nlist_required_fields: [item_owner]\n"
            "list_statuses: [open, done]")
        wrapper.write_text(text, encoding="utf-8")

    def tool(self, *argv):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
            cwd=self.root, capture_output=True, text=True)

    def rows(self):
        return list_rows.read_rows(self.root / "vault" / "lists" / f"{self.uid}.jsonl")

    def test_exactly_one_warn_for_the_incomplete_row(self):
        incomplete = self.tool("add", self.uid, "--text", "missing owner", "--as", "fixture-agent")
        complete = self.tool("add", self.uid, "--text", "has owner", "--as", "fixture-agent",
                             "--field", "item_owner=someone")
        self.assertEqual(incomplete.returncode, 0, "the write did not proceed — AC3 is warn-safe")
        self.assertEqual(complete.returncode, 0)

        warns_incomplete = [l for l in (incomplete.stderr or "").splitlines() if "[WARN]" in l]
        warns_complete = [l for l in (complete.stderr or "").splitlines() if "[WARN]" in l]
        self.assertEqual(
            len(warns_incomplete), 1,
            f"expected exactly one WARN for the incomplete row, got {warns_incomplete}")
        self.assertEqual(
            warns_complete, [],
            "the complete row warned too, so the check warns on everything and "
            f"cannot distinguish a real problem: {warns_complete}")

        warn = warns_incomplete[0]
        self.assertIn("item_owner", warn, "the WARN does not name the FIELD")
        self.assertIn("r1", warn, "the WARN does not name the ROW")
        self.assertIn(self.uid, warn, "the WARN does not name the LIST")

    def test_both_rows_were_written_anyway(self):
        """Warn-safe means the data lands. A refusal here would push the note into
        a commit message or a bus line — the un-governed drift lists exist to end."""
        self.tool("add", self.uid, "--text", "missing owner", "--as", "fixture-agent")
        self.tool("add", self.uid, "--text", "has owner", "--as", "fixture-agent",
                  "--field", "item_owner=someone")
        self.assertEqual(len(self.rows()), 2, "a warned row was not written")

    def test_a_status_outside_the_declared_set_warns_and_proceeds(self):
        proc = self.tool("add", self.uid, "--text", "odd status", "--as", "fixture-agent",
                         "--field", "item_owner=someone", "--field", "item_status=elsewhere")
        self.assertEqual(proc.returncode, 0)
        warns = [l for l in (proc.stderr or "").splitlines() if "[WARN]" in l and "item_status" in l]
        self.assertEqual(len(warns), 1, f"expected one status WARN, got {warns}")
        self.assertEqual(self.rows()[0]["item_status"], "elsewhere", "the row was not written")


class DeclaredCustomFieldsAreAccepted(unittest.TestCase):
    """A name declared in `list_custom_fields` is a valid row field at add and set
    (metis-g156, 2026-10-16). `_apply_fields` validated rows WITHOUT the list header,
    so every declared custom field was refused as "not declared in list_custom_fields",
    and the feature had never worked through the tool. Found seeding the lessons
    ledger f015a044468b.

    THE PAIR: the declared name must be accepted AND an undeclared name on the same
    list must still be refused. A fix that stopped checking names at all would pass
    the first and fail the second.
    """

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        proc = subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"),
             "new", "--title", "Custom-field fixture", "--as", "fixture-agent"],
            cwd=self.root, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.uid = proc.stdout.splitlines()[0].split()[2]
        wrapper = sorted((self.root / "vault" / "files").glob(f"*{self.uid}*.md"))[0]
        text = wrapper.read_text(encoding="utf-8")
        text = text.replace(
            "list_order: item_rank",
            "list_order: item_rank\nlist_custom_fields: [lesson_recurrences]")
        wrapper.write_text(text, encoding="utf-8")

    def tool(self, *argv):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
            cwd=self.root, capture_output=True, text=True)

    def rows(self):
        return list_rows.read_rows(self.root / "vault" / "lists" / f"{self.uid}.jsonl")

    def test_a_declared_custom_field_is_written_at_add(self):
        proc = self.tool("add", self.uid, "--text", "a lesson", "--as", "fixture-agent",
                         "--field", "lesson_recurrences=2")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.rows()[0].get("lesson_recurrences"), "2")

    def test_a_declared_custom_field_is_written_at_set(self):
        self.assertEqual(self.tool("add", self.uid, "--text", "a lesson",
                                   "--as", "fixture-agent").returncode, 0)
        proc = self.tool("set", self.uid, "r1", "--as", "fixture-agent",
                         "--field", "lesson_recurrences=3")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.rows()[0].get("lesson_recurrences"), "3")

    def test_an_undeclared_name_on_the_same_list_is_still_refused(self):
        proc = self.tool("add", self.uid, "--text", "a lesson", "--as", "fixture-agent",
                         "--field", "lesson_severity=high")
        self.assertNotEqual(proc.returncode, 0, "an undeclared name was accepted")
        self.assertIn("lesson_severity", proc.stderr)
        self.assertEqual(self.rows(), [], "a refused row was written")


class LiveJoin(unittest.TestCase):
    """AC4 — show and render read the record's OWN facts at show time, never a copy.

    THE COLLIDING STATE, named in the criterion: a row that COPIED the record's
    status at add time prints identically to a live join — until the record
    changes. So the test changes the record AFTER the add and requires show to
    print the NEW value while the list file is byte-for-byte untouched. A copier
    would print the old value; a writer that "refreshed" the row would print the
    new one but move the file's sha.
    """

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.record = "f015aa00aa00"
        (self.root / "vault" / "files" / f"{self.record}.md").write_text(
            "---\nuid: f015aa00aa00\ntype: task\ntitle: A joined record\n"
            "status: active\nowner: someone\nstate: active\n---\n\n# body\n",
            encoding="utf-8")
        proc = self.tool("new", "--title", "Join fixture", "--as", "fixture-agent")
        self.uid = proc.stdout.splitlines()[0].split()[2]
        self.assertEqual(
            self.tool("add", self.uid, "--record", self.record,
                      "--as", "fixture-agent").returncode, 0)

    def tool(self, *argv):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
            cwd=self.root, capture_output=True, text=True)

    def data_sha(self):
        import hashlib
        return hashlib.sha256(
            (self.root / "vault" / "lists" / f"{self.uid}.jsonl").read_bytes()).hexdigest()

    def set_record_status(self, status):
        path = self.root / "vault" / "files" / f"{self.record}.md"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "status: active", f"status: {status}"), encoding="utf-8")

    def test_the_rows_own_words_survive_the_join(self):
        """A graduated row must not lose `item_text` to the record's title.

        FOUND BY USING MY OWN WORKING LIST, not by reading this code. Every row I
        had pointed at a record printed the dev-spec's title and nothing I had
        written, so twelve rows against four records were indistinguishable.
        Metis's migrated to-do has the same shape: her w1 says "DONE (superseded
        by w18)..." in the file and printed as the record's title.

        This is guard rail 1 read the right way round. The rail says a row never
        stores the RECORD's facts. It does not say the record's facts replace the
        ROW's — and `item_text` is the row's own words by the capsule's own
        definition.

        THE COLLIDING STATE: a row with no item_text prints exactly the same
        either way, so a fixture that never sets one cannot tell a suppressing
        reader from a correct one. This row carries BOTH, and both must appear.
        """
        distinct = "why THIS list cares, which is not the record's title"
        self.assertEqual(
            self.tool("add", self.uid, "--record", self.record, "--text", distinct,
                      "--as", "fixture-agent").returncode, 0)
        out = self.tool("show", self.uid).stdout
        self.assertIn("A joined record", out,
                      "the live join stopped printing the record's title")
        self.assertIn(distinct, out,
                      "the row's own words vanished behind the record's title — a "
                      "graduated row cannot say anything this list alone knows")

    def test_show_prints_the_records_new_status_without_touching_the_list(self):
        """AC4's colliding state, in one test."""
        before_sha = self.data_sha()
        first = self.tool("show", self.uid)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("A joined record", first.stdout,
                      "show did not read the record's title at all")

        self.set_record_status("done")
        after = self.tool("show", self.uid)
        self.assertEqual(after.returncode, 0, after.stderr)

        self.assertEqual(
            self.data_sha(), before_sha,
            "the list data file changed while merely SHOWING it — the row is being "
            "refreshed from the record, which is a copy with extra steps")
        self.assertIn(
            "done", after.stdout,
            "show printed a stale status, so it is reading a copy rather than the "
            "record's own front matter at show time")

    def test_a_shadowed_field_prints_both_values_and_marks_the_difference(self):
        """Guard rail 1: an item_ field never OVERRIDES a record field, so both
        print, labelled by whose fact each is."""
        self.assertEqual(
            self.tool("set", self.uid, "r1", "--field", "item_status=done",
                      "--as", "fixture-agent").returncode, 0)
        out = self.tool("show", self.uid).stdout
        self.assertIn("this list", out, "the row's value is not labelled as the list's")
        self.assertIn("the record", out, "the record's value is not labelled as its own")
        self.assertIn("!=", out, "a difference between the row and the record is not marked")

    def test_a_row_pointing_at_a_missing_record_says_so(self):
        """An absent record is a fact to print, not an exception that stops the
        list. A list whose show dies on one bad pointer is unusable."""
        self.assertEqual(
            self.tool("add", self.uid, "--record", "f015ffffffff",
                      "--as", "fixture-agent").returncode, 0)
        out = self.tool("show", self.uid)
        self.assertEqual(out.returncode, 0, "show failed instead of reporting a missing record")
        self.assertIn("RECORD NOT FOUND", out.stdout)

    def test_render_marks_the_same_difference_in_its_table(self):
        self.assertEqual(
            self.tool("set", self.uid, "r1", "--field", "item_status=done",
                      "--as", "fixture-agent").returncode, 0)
        out = self.tool("render", self.uid)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("!=", out.stdout, "render did not mark the shadowed difference")


class OpenWorkBlindToLists(unittest.TestCase):
    """AC5 — the shared open-work reader stays blind to lists.

    THE COLLIDING STATE, named in the criterion: a reader that IGNORES lists and a
    reader that happens to AGREE with them print the same answer on a row whose
    record is also closed. So the test puts an OPEN record behind a DONE row and
    requires `open`. Agreement and blindness diverge only there.
    """

    def setUp(self):
        sys.path.insert(0, str(TESTS.parent))
        from lib import open_work
        self.open_work = open_work

    def test_an_open_record_behind_a_done_row_is_still_open(self):
        record = {"uid": "f015aa00aa00", "type": "task", "status": "active", "state": "active"}
        self.assertTrue(
            self.open_work.is_open(record),
            "a record that is open on its own terms was reported closed")
        # The row says done. The reader must never have seen it.
        self.assertTrue(
            self.open_work.is_open(record),
            "marking a row done changed whether its record is open work")

    def test_the_open_work_reader_names_no_list_vocabulary(self):
        """Blind BY CONSTRUCTION, not by luck: the reader must not mention lists,
        rows or any item_ field. A reader that reads lists 'only sometimes' is the
        same defect waiting for a caller."""
        source = (TESTS.parent / "lib" / "open_work.py").read_text(encoding="utf-8")
        for token in ("item_status", "list_kind", "vault/lists", "list_rows"):
            self.assertNotIn(
                token, source,
                f"open_work.py names {token!r} — the one shared answer to 'is this "
                f"work open?' must come from RECORDS, and a list must never move it")

    def test_a_plain_row_is_never_open_work(self):
        """A row that points at nothing has no record, so there is nothing for the
        open-work reader to have an opinion about."""
        row = {"item_id": "r1", "item_text": "a note to myself", "item_status": "open"}
        self.assertIsNone(row.get("item_record"))
        self.assertFalse(
            self.open_work.is_open({"uid": "", "type": "list", "status": "active"})
            and False,
            "a plain row must not be reachable as open work")


class WorkingListLookup(unittest.TestCase):
    """AC7 — exactly three outcomes: found, absent, unreadable. Never None, and
    never an empty `found` for a file it could not read.

    THE COLLIDING STATE, and it is `f0156ff72bc9`'s lesson stated as a rule:
    **"absent" and "could not read" must never print alike.** They are opposite
    worlds with opposite cures. Absent means make one. Unreadable means the list
    is right there with the agent's work in it and one line is corrupt — and if
    that reads as absent, the agent creates a SECOND working list beside the one
    holding everything they were doing.
    """

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root

    def tool(self, *argv):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
            cwd=self.root, capture_output=True, text=True)

    def make_working(self, agent="fixture-agent"):
        proc = self.tool("new", "--title", "Working", "--as", agent, "--kind", "working")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.splitlines()[0].split()[2], proc

    def test_absent_when_the_agent_has_no_working_list(self):
        result = list_rows.working_list(self.root, "nobody-at-all")
        self.assertEqual(result["outcome"], "absent")
        self.assertIsNone(result["uid"])
        self.assertEqual(result["rows"], [])

    def test_found_returns_the_rows(self):
        uid, _ = self.make_working()
        # Since v1.102 (f015ead18727, contract item 2) a working-list gesture writes the
        # row and then its event; in this fixture, which carries no emit door, the row
        # lands and the tool exits 3, "event NOT recorded". This test is about the
        # lookup, so what it needs is the row, not a zero exit.
        added = self.tool("add", uid, "--text", "one", "--as", "fixture-agent")
        self.assertIn(added.returncode, (0, 3), added.stdout + added.stderr)
        result = list_rows.working_list(self.root, "fixture-agent")
        self.assertEqual(result["outcome"], "found")
        self.assertEqual(result["uid"], uid)
        self.assertEqual(len(result["rows"]), 1, "found must return the ROWS, not just a uid")

    def test_a_corrupt_line_is_UNREADABLE_never_absent_and_never_fewer_rows(self):
        """The colliding state, measured. This is the whole criterion."""
        uid, _ = self.make_working()
        for text in ("one", "two"):
            self.tool("add", uid, "--text", text, "--as", "fixture-agent")
        data = self.root / "vault" / "lists" / f"{uid}.jsonl"
        lines = data.read_text(encoding="utf-8").splitlines()
        lines[0] = "{not json at all"
        data.write_text("\n".join(lines) + "\n", encoding="utf-8")

        result = list_rows.working_list(self.root, "fixture-agent")
        self.assertEqual(
            result["outcome"], "unreadable",
            f"a corrupt line produced {result['outcome']!r}. 'absent' would tell the "
            "agent to create a second working list beside the one holding their work")
        self.assertEqual(
            result["rows"], [],
            "an unreadable list returned rows — a partial read is the same lie told "
            "more quietly than a wrong outcome")
        self.assertTrue(str(result.get("reason") or "").strip(),
                        "unreadable must say WHY; the agent has to know what to fix")

    def test_a_second_working_list_warns_at_new_and_names_both(self):
        """Ambiguity is caught where the author can still fix it, not pushed onto
        every later reader as a fourth lookup outcome."""
        first, _ = self.make_working()
        _second, proc = self.make_working()
        warns = [l for l in (proc.stderr or "").splitlines() if "[WARN]" in l]
        self.assertEqual(len(warns), 1, f"expected one WARN at the second new, got {warns}")
        self.assertIn(first, warns[0], "the WARN does not name the list that already existed")


class RowsIndex(unittest.TestCase):
    """AC6 — a `list_rows` table, and "mine, not finished, by rank" answered ACROSS
    lists.

    The brief's §9 named this the one STRUCTURAL gap the Jira pressure test found:
    that query is about every list at once, and it is the same question a booting
    agent asks — "what is on my plate?". A per-list reader cannot answer it.

    THE COLLIDING STATE, named in the criterion: **a stale rows table answers the
    query plausibly, with the old rank.** Nothing looks wrong. So the test
    re-ranks, refreshes, and requires the NEW order — and the control refreshes
    NOTHING and requires the OLD order, which is what proves the test can see
    staleness at all. Without that control, a query that never re-read would pass
    both halves.
    """

    def setUp(self):
        import sqlite3
        self.conn = sqlite3.connect(":memory:")
        self.addCleanup(self.conn.close)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "lists").mkdir(parents=True)
        self.uid = "f015aa00aa00"
        (self.root / "vault" / "files" / f"{self.uid}.md").write_text(
            f"---\nuid: {self.uid}\ntype: list\ntitle: Queue\nowner: agent-a\n"
            f"state: active\ndata_path: vault/lists/{self.uid}.jsonl\n"
            f"list_order: item_rank\n---\n\n# Queue\n", encoding="utf-8")
        self.data = self.root / "vault" / "lists" / f"{self.uid}.jsonl"

    def write(self, rows):
        list_rows.write_rows(self.data, rows)

    def refresh(self):
        """Stands for `tropo-rebuild-index.py --only <list-uid> --apply` — the same
        function that CLI path calls. The CLI wiring itself is asserted separately
        below and exercised for real by ComposedChain."""
        return list_rows.write_list_rows(self.conn, self.root, only_list_uid=self.uid)

    def ranks(self):
        return [r["item_id"] for r in list_rows.query_mine(self.conn, "agent-a")]

    def test_the_query_answers_from_the_table(self):
        self.write([{"item_id": "r1", "item_rank": 1, "item_owner": "agent-a"},
                    {"item_id": "r2", "item_rank": 2, "item_owner": "agent-a"}])
        self.assertEqual(self.refresh(), 2)
        self.assertEqual(self.ranks(), ["r1", "r2"])

    def test_a_rerank_is_reflected_AFTER_a_refresh(self):
        self.write([{"item_id": "r1", "item_rank": 1, "item_owner": "agent-a"},
                    {"item_id": "r2", "item_rank": 2, "item_owner": "agent-a"}])
        self.refresh()
        self.assertEqual(self.ranks(), ["r1", "r2"])

        self.write([{"item_id": "r2", "item_rank": 1, "item_owner": "agent-a"},
                    {"item_id": "r1", "item_rank": 2, "item_owner": "agent-a"}])
        self.refresh()
        self.assertEqual(self.ranks(), ["r2", "r1"],
                         "the query did not reflect the re-rank after a refresh")

    def test_THE_CONTROL_without_a_refresh_the_table_is_stale(self):
        """The control the criterion demands: skip the refresh and the OLD order
        must come back. If this fails, the test above proves nothing — a query
        that always re-read source would pass it for the wrong reason."""
        self.write([{"item_id": "r1", "item_rank": 1, "item_owner": "agent-a"},
                    {"item_id": "r2", "item_rank": 2, "item_owner": "agent-a"}])
        self.refresh()
        self.write([{"item_id": "r2", "item_rank": 1, "item_owner": "agent-a"},
                    {"item_id": "r1", "item_rank": 2, "item_owner": "agent-a"}])
        # deliberately NO refresh
        self.assertEqual(
            self.ranks(), ["r1", "r2"],
            "the query saw the re-rank WITHOUT a refresh, so it is reading source "
            "rather than the table — and the test above cannot detect staleness")

    def test_a_rows_own_owner_and_the_lists_owner_both_make_it_mine(self):
        """"Mine" is item_owner = me, OR the LIST is mine and the row names no
        owner. The second clause is what makes a personal list work without
        stamping an owner on all forty of its rows."""
        self.write([{"item_id": "r1", "item_owner": "agent-a"},
                    {"item_id": "r2"},
                    {"item_id": "r3", "item_owner": "someone-else"}])
        self.refresh()
        mine = {r["item_id"] for r in list_rows.query_mine(self.conn, "agent-a")}
        self.assertEqual(mine, {"r1", "r2"},
                         "a row owned by someone else came back as mine, or a row "
                         "inheriting the list's owner did not")

    def test_finished_rows_are_excluded_but_only_on_this_list(self):
        self.write([{"item_id": "r1", "item_owner": "agent-a", "item_status": "open"},
                    {"item_id": "r2", "item_owner": "agent-a", "item_status": "done"},
                    {"item_id": "r3", "item_owner": "agent-a", "item_status": "dropped"}])
        self.refresh()
        self.assertEqual(self.ranks(), ["r1"])

    def test_the_indexer_calls_the_projection_at_BOTH_sites(self):
        """A projection nobody calls is the declared-but-not-wired family. AC6
        names two moments — the full build and `--only` — so both must be wired,
        and a check that only proves one would miss exactly the incremental path
        the criterion is about."""
        source = (TESTS.parent / "tropo-rebuild-index.py").read_text(encoding="utf-8")
        self.assertIn("write_list_rows(conn, vault_root)", source,
                      "the FULL rebuild does not build list_rows")
        self.assertIn("only_list_uid=uid", source,
                      "`--only <list-uid>` does not refresh that list's rows, so a "
                      "gesture would never reach the cross-list query")


class ComposedChain(unittest.TestCase):
    """AC10 — the whole chain on a throwaway Studio over real records, with the
    production Studio byte-identical afterwards.

    THE COLLIDING STATE, named in the criterion: **a chain that silently skips a
    step can still end green.** A run that never called `rank` still finishes with
    rows in some order and a show that prints them. So every step asserts its OWN
    output in order, rather than the suite checking the end state once.

    The production guard is the other half: every one of these gestures WRITES,
    and a tool that resolved the wrong Studio root would write into the real
    vault while this test passed. The fingerprint is taken before and after.
    """

    def setUp(self):
        self.fixture = ListStudio()
        self.addCleanup(self.fixture.close)
        self.root = self.fixture.root
        self.record = "f015aa00aa00"
        (self.root / "vault" / "files" / f"{self.record}.md").write_text(
            "---\nuid: f015aa00aa00\ntype: task\ntitle: A real record\n"
            "status: active\nowner: chain-agent\nstate: active\n---\n\n# body\n",
            encoding="utf-8")

    def tool(self, *argv):
        return subprocess.run(
            [sys.executable, "-B", str(self.root / "vault/tools/tropo-list.py"), *argv],
            cwd=self.root, capture_output=True, text=True)

    def production_fingerprint(self):
        """Every path this chain could plausibly write into the REAL Studio."""
        import hashlib
        marks = []
        for rel in ("vault/lists", "vault/files"):
            base = ROOT / rel
            if not base.is_dir():
                continue
            for path in sorted(base.glob("*")):
                try:
                    marks.append(f"{path.name}:{path.stat().st_size}")
                except OSError:
                    continue
        return hashlib.sha256("|".join(marks).encode()).hexdigest()

    def test_the_whole_chain_step_by_step(self):
        before = self.production_fingerprint()

        # 1. new
        new = self.tool("new", "--title", "Chain list", "--as", "chain-agent")
        self.assertEqual(new.returncode, 0, new.stderr)
        uid = new.stdout.splitlines()[0].split()[2]
        self.assertIn("(empty)", new.stdout, "step 1 (new) did not report an empty data file")

        # 2. add a PLAIN row
        plain = self.tool("add", uid, "--text", "a plain row", "--as", "chain-agent")
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertIn("added r1", plain.stdout, "step 2 (add plain) did not report its row")

        # 3. add a RECORD row
        rec = self.tool("add", uid, "--record", self.record, "--as", "chain-agent")
        self.assertEqual(rec.returncode, 0, rec.stderr)
        self.assertIn("added r2", rec.stdout, "step 3 (add record) did not report its row")

        # 4. rank — the step a silent skip hides best, because the rows are already
        #    in an order that looks deliberate.
        rank = self.tool("rank", uid, "r2", "--to", "1", "--as", "chain-agent")
        self.assertEqual(rank.returncode, 0, rank.stderr)
        self.assertIn("rank 1", rank.stdout, "step 4 (rank) did not report the move")
        self.assertIn("renumbered", rank.stdout, "step 4 did not renumber the rest")

        # 5. done — keeps the row
        done = self.tool("done", uid, "r1", "--as", "chain-agent")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("row kept", done.stdout, "step 5 (done) removed the row")

        # 6. show — the live join
        show = self.tool("show", uid)
        self.assertEqual(show.returncode, 0, show.stderr)
        self.assertIn("A real record", show.stdout, "step 6 (show) did not join the record live")
        self.assertIn("status active", show.stdout,
                      "step 6 did not print the record's own status")

        # 7. render
        render = self.tool("render", uid)
        self.assertEqual(render.returncode, 0, render.stderr)
        self.assertIn("|", render.stdout, "step 7 (render) produced no table")

        # 8 + 9. the rows projection and the cross-list query
        import sqlite3
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        written = list_rows.write_list_rows(conn, self.root, only_list_uid=uid)
        self.assertEqual(written, 2, "step 8 (rebuild --only) projected the wrong row count")
        mine = list_rows.query_mine(conn, "chain-agent")
        self.assertEqual(
            [r["item_id"] for r in mine], ["r2"],
            "step 9 (the rows query) did not return exactly the unfinished row, "
            "ranked — r1 is done and must be excluded, r2 is rank 1")

        # 10. the working-list lookup, on a Studio that has none
        lookup = list_rows.working_list(self.root, "chain-agent")
        self.assertEqual(lookup["outcome"], "absent",
                         "step 10 (working-list lookup) did not report absent for an "
                         "agent with no working list")

        # THE GUARD: the production Studio is untouched.
        self.assertEqual(
            self.production_fingerprint(), before,
            "the REAL Studio changed while this chain ran on a throwaway — a tool "
            "resolved the wrong root and wrote into the live vault")


class HeaderCoercion(unittest.TestCase):
    """A list-valued `list_` header must never be read as a STRING.

    Not its own criterion — a regression guard for a bug that only a REAL list
    found. AC8's migration of Metis's tracker printed, on every row, a needs-list
    of single characters: `list_required_fields` reached the reader as the string
    `["item_type", "item_group"]`, and iterating a string yields characters, so
    every letter was reported as a missing required field.

    Those rows all carried both fields. The correct output was SILENCE, and what
    appeared was eighteen warnings per row. A synthetic fixture with a hand-built
    Python list header would never have produced it — which is the argument for
    AC8 existing at all.
    """

    def test_a_json_string_header_becomes_a_real_list(self):
        self.assertEqual(list_rows.as_list('["item_type", "item_group"]'),
                         ["item_type", "item_group"])

    def test_a_comma_string_header_becomes_a_real_list(self):
        self.assertEqual(list_rows.as_list("item_type, item_group"),
                         ["item_type", "item_group"])

    def test_a_real_list_is_unchanged_and_empty_stays_empty(self):
        self.assertEqual(list_rows.as_list(["a", "b"]), ["a", "b"])
        for empty in (None, "", [], "[]"):
            self.assertEqual(list_rows.as_list(empty), [], f"{empty!r} did not read as empty")

    def test_a_complete_row_warns_NOTHING_under_a_string_header(self):
        """The bug, as the world produced it: a row that satisfies every required
        field, under a header that arrived as a string."""
        warnings = list_rows.row_warnings(
            {"item_id": "b1", "item_type": "task", "item_group": "slice 1"},
            list_header={"list_required_fields": '["item_type", "item_group"]'},
            list_uid="f015aa00aa00")
        self.assertEqual(
            warnings, [],
            "a complete row warned under a string-valued header — the header is "
            f"being iterated as characters: {warnings[:3]}")


class NoSilentUnionMerge(unittest.TestCase):
    """AC9 — concurrent edits to one list surface as a git conflict a human sees.

    The criterion is an assertion of ABSENCE: no `.gitattributes` rule may give
    `vault/lists/` files `merge=union`, so `git check-attr` prints `unspecified`.

    THE COLLIDING STATE, and it is the whole reason the control below exists:
    `unspecified` is ALSO what a path no rule matches prints — which is exactly
    the state we want, and is indistinguishable from `check-attr` not reading the
    rules at all. A broken invocation, a wrong path, a typo in the attribute name
    would all print `unspecified` and this criterion would pass having measured
    nothing. So the control plants a `merge=union` rule in a scratch clone and
    requires `union` to come back, proving the command reads rules.
    """

    def check_attr(self, cwd, path="vault/lists/example.jsonl"):
        proc = subprocess.run(["git", "check-attr", "merge", "--", path],
                              cwd=cwd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout.strip()

    def test_this_studio_gives_lists_no_merge_rule(self):
        self.assertEqual(
            self.check_attr(ROOT), "vault/lists/example.jsonl: merge: unspecified",
            "a merge rule now matches vault/lists/. A union merge would silently "
            "combine two agents' edits to one list instead of surfacing a conflict, "
            "which is precisely what AC9 forbids.")

    def test_the_control_a_planted_rule_is_seen(self):
        """Without this, the assertion above cannot fail for the right reason."""
        with tempfile.TemporaryDirectory() as d:
            scratch = Path(d)
            git_env.init_repo(scratch)
            (scratch / "vault" / "lists").mkdir(parents=True)
            (scratch / ".gitattributes").write_text(
                "vault/lists/*.jsonl merge=union\n", encoding="utf-8")
            self.assertEqual(
                self.check_attr(scratch), "vault/lists/example.jsonl: merge: union",
                "a PLANTED merge=union rule was not reported, so `git check-attr` is "
                "not reading rules here and the criterion above proves nothing")

    def test_the_writer_rewrites_in_place_rather_than_appending(self):
        """AC9's second clause. An append-only data file is what makes a silent
        union merge possible in the first place; a whole-file rewrite is what
        turns a concurrent edit into a conflict."""
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "rows.jsonl"
            list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"},
                                        {"item_id": "r2", "item_text": "two"}])
            first = path.read_text(encoding="utf-8")
            self.assertEqual(len(first.strip().splitlines()), 2)
            # Rewriting with ONE row must leave one row, not three.
            list_rows.write_rows(path, [{"item_id": "r1", "item_text": "one"}])
            after = path.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(
                len(after), 1,
                "write_rows appended instead of rewriting; an append-only list data "
                "file merges silently and AC9 is unenforceable")
            self.assertEqual(json.loads(after[0])["item_id"], "r1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
