"""f01592f200c8 (Agent Lifecycle v4 slice 1): one boot view replaces six boot reads.

One class per criterion as the build reaches it (the dev-spec's committed_substrate names this file).
Step 1, the identity text API, is `IdentityTextApi`: `lib.boot_identity.identity_texts` returns the
Charter, Soul and Boot-Extension verbatim and once, withholds everything else BY NAME with its line and
bytes, and writes nothing. The view's own Identity class (AC1, `IdentityWholeOnceHistoryHome`) comes
with the builder in step 3 and checks the view against these texts.

Run: PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_boot_view_f01592f200c8.py -v
"""
from __future__ import annotations

import hashlib
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import boot_identity as bi  # noqa: E402

CREW = ("argus", "metis", "talos", "vela", "orpheus")

# One sentinel per region of a fixture entry. Each must end up in exactly one place: a delivered
# section's text, or the bytes a withheld entry points at.
S = {k: "SENTINEL-" + k.upper() for k in
     ("front", "preamble", "charter", "soul", "ext", "notes", "lineage", "letter", "block", "body")}

SOUL_TEXT = "{} You are Sage. ".format(S["soul"]) + "A real soul is longer than a stub. " * 20
STUB = "Soul is authored inline in §Boot-Extension. There is no separate soul file."


def _entry(soul: str) -> str:
    return (
        "---\nuid: cccc0001\ntype: agent\nnote: {front}\n---\n\n"
        "# Sage — Unified Agent Entry\n\n*{preamble}*\n\n---\n\n"
        "## §Charter\n\nSage reads sources. {charter}\n\n### 1. IDENTITY\n\nThe reader.\n\n---\n\n"
        "## §Soul\n\n{soul_text}\n\n---\n\n"
        "## §Boot-Extension\n\n{ext} Boot extension body.\n\n## Group 5 — Startup Signal\n\nSay hello.\n\n---\n\n"
        "## §Status-Notes\n\n**G9 RETIRED.** {notes}\n\n"
        "## §Lineage\n\n{lineage}\n"
    ).format(soul_text=soul, **S)


def _studio(tmp: Path) -> Path:
    root = tmp / "studio"
    for d in ("agents/sage", "vault/agents", "vault/files", "playbook-runs/agent-activation-sage-G1-2026-10-04"):
        (root / d).mkdir(parents=True)
    (root / "playbook-runs/agent-activation-sage-G1-2026-10-04/run.jsonl").write_text(
        '{"event": "run_created"}\n', encoding="utf-8")
    return root


def _activation(root: Path, **fields) -> None:
    fm = "".join("{}: {}\n".format(k, v) for k, v in fields.items())
    (root / "agents/sage/sage-activation.md").write_text(
        "---\n" + fm + "---\n\n# Sage — Activation\n", encoding="utf-8")


def _withheld_raw(root: Path, w: dict) -> str:
    """The bytes a withheld entry points at, read from the FILE by its own line and byte count:
    an independent check that `line` and `bytes` locate the part."""
    raw = (root / w["source"]).read_bytes()
    lines = raw.splitlines(keepends=True)
    start = sum(len(ln) for ln in lines[: w["line"] - 1])
    return raw[start: start + w["bytes"]].decode("utf-8")


def _snapshot(root: Path) -> dict:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


class IdentityTextApi(unittest.TestCase):
    """Step 1: the non-recording identity text API the view builder will call."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bootview-identity-"))
        self.root = _studio(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _shape_a(self, soul: str = SOUL_TEXT) -> Path:
        _activation(self.root, agent_uid="cccc0001")
        entry = self.root / "vault/agents/cccc0001.md"
        entry.write_text(_entry(soul), encoding="utf-8")
        return entry

    def assertPlacedOnce(self, out, sentinel: str):
        """In exactly one delivered text, or else inside exactly one withheld part's bytes."""
        delivered = sum(s.text.count(sentinel) for s in out.sections)
        withheld = sum(_withheld_raw(self.root, w).count(sentinel) for w in out.withheld)
        self.assertEqual(1, delivered + withheld,
                         "{}: delivered {} time(s), withheld {} time(s)".format(sentinel, delivered, withheld))
        return delivered == 1

    def test_shape_a_delivers_three_sections_verbatim_and_withholds_the_rest_by_name(self):
        entry = self._shape_a()
        out = bi.identity_texts(self.root, "sage")
        self.assertEqual("A", out.shape)
        self.assertEqual(["Charter", "Soul", "Boot-Extension"], [s.name for s in out.sections])
        text = entry.read_text(encoding="utf-8")
        for name, title in (("Charter", "charter"), ("Soul", "soul"), ("Boot-Extension", "boot-extension")):
            with self.subTest(section=name):
                section = next(s for s in out.sections if s.name == name)
                self.assertEqual(bi.extract_section(text, (title,))[1], section.text)
                self.assertEqual("vault/agents/cccc0001.md", section.source)
        for key in ("charter", "soul", "ext"):
            self.assertTrue(self.assertPlacedOnce(out, S[key]), key + " was not delivered")
        for key in ("front", "preamble", "notes", "lineage"):
            self.assertFalse(self.assertPlacedOnce(out, S[key]), key + " was delivered")
        parts = {w["part"]: w for w in out.withheld}
        self.assertEqual({"frontmatter", "preamble", "§Status-Notes", "§Lineage"}, set(parts))
        self.assertIn("history", parts["§Status-Notes"]["reason"])
        self.assertEqual([], out.absent)

    def test_a_redirecting_soul_is_delivered_once_with_the_redirect_stated(self):
        self._shape_a(soul=STUB)
        out = bi.identity_texts(self.root, "sage")
        self.assertTrue(out.soul_redirect)
        self.assertEqual(["Charter", "Soul"], [s.name for s in out.sections])
        soul = out.sections[1]
        self.assertIn(S["ext"], soul.text)
        self.assertIn("redirects", soul.note)
        self.assertTrue(self.assertPlacedOnce(out, S["ext"]))
        stub = [w for w in out.withheld if w["part"] == "§Soul"]
        self.assertEqual(1, len(stub), out.withheld)
        self.assertIn("redirect stub", stub[0]["reason"])
        self.assertIn(STUB, _withheld_raw(self.root, stub[0]))

    def test_shape_c_delivers_the_charter_body_and_the_raw_soul_block(self):
        block = ('soul:\n  role: "Research lead"\n  values:\n    - "Read first."\n'
                 '    - "{}"\n  voice: "Plain."\n').format(S["block"])
        front = "---\nuid: dddd0001\ntype: charter\n" + block + "owner: Mike\n---\n"
        body = "\n# Sage — Charter\n\n## Identity\n\nYou are Sage. {}\n".format(S["body"])
        (self.root / "agents/sage/sage-charter.md").write_text(front + body, encoding="utf-8")
        _activation(self.root, charter_file="agents/sage/sage-charter.md")
        out = bi.identity_texts(self.root, "sage")
        self.assertEqual("C", out.shape)
        self.assertEqual(["Charter", "Soul"], [s.name for s in out.sections])
        self.assertEqual(body, out.sections[0].text)
        self.assertEqual(block, out.sections[1].text)
        rest = [w for w in out.withheld if w["part"] == "frontmatter"]
        self.assertEqual(len(front.encode()) - len(block.encode()), rest[0]["bytes"])
        self.assertEqual(1, len(out.absent))
        self.assertIn("Boot-Extension", out.absent[0])

    def test_shape_d_without_a_soul_block_says_the_soul_is_inside_the_charter(self):
        charter = "---\nuid: dddd0002\ntype: charter\n---\n\n## 4. SOUL\n\nSage. {}\n".format(S["body"])
        (self.root / "vault/files/dddd0002.md").write_text(charter, encoding="utf-8")
        (self.root / "agents/sage/agent-boot.extension.md").write_text(
            "# Boot extension\n\n{}\n".format(S["ext"]), encoding="utf-8")
        _activation(self.root, charter_uid="dddd0002")
        out = bi.identity_texts(self.root, "sage")
        self.assertEqual("D", out.shape)
        self.assertEqual(["Charter", "Boot-Extension"], [s.name for s in out.sections])
        self.assertIn("soul resolved inside this text", out.sections[0].note)
        self.assertEqual("agents/sage/agent-boot.extension.md", out.sections[1].source)
        self.assertTrue(self.assertPlacedOnce(out, S["body"]))
        self.assertTrue(self.assertPlacedOnce(out, S["ext"]))

    def test_shape_b_delivers_the_letter_and_names_the_missing_charter(self):
        (self.root / "agents/sage/soul.md").write_text("Sage's letter. {}\n".format(S["letter"]), encoding="utf-8")
        _activation(self.root, soul_letter="agents/sage/soul.md")
        out = bi.identity_texts(self.root, "sage")
        self.assertEqual("B", out.shape)
        self.assertEqual(["Soul"], [s.name for s in out.sections])
        self.assertTrue(self.assertPlacedOnce(out, S["letter"]))
        self.assertTrue(any(a.startswith("Charter") for a in out.absent), out.absent)
        self.assertTrue(any(a.startswith("Boot-Extension") for a in out.absent), out.absent)

    def test_an_unresolved_agent_gets_no_sections_and_its_tried_list(self):
        _activation(self.root, type="activation")
        out = bi.identity_texts(self.root, "sage")
        self.assertEqual(bi.STATUS_NOT_RESOLVED, out.status)
        self.assertEqual([], out.sections)
        self.assertEqual(["A", "C", "D", "B"], [shape for shape, _ in out.tried])

    def test_building_the_texts_writes_nothing_anywhere(self):
        """AC1's journal-untouched check, widened to every file in the Studio, plain and redirected."""
        for soul in (SOUL_TEXT, STUB):
            with self.subTest(redirect=soul is STUB):
                self._shape_a(soul=soul)
                before = _snapshot(self.root)
                bi.identity_texts(self.root, "sage")
                self.assertEqual(before, _snapshot(self.root))

    def test_the_live_crew_resolve_with_status_notes_withheld(self):
        for slug in CREW:
            with self.subTest(agent=slug):
                out = bi.identity_texts(ROOT, slug)
                self.assertTrue(out.status in (bi.STATUS_RESOLVED, bi.STATUS_SHORT), out.tried)
                self.assertEqual("A", out.shape)
                self.assertEqual(["Charter", "Soul", "Boot-Extension"], [s.name for s in out.sections])
                notes = [w for w in out.withheld if w["part"] == "§Status-Notes"]
                self.assertEqual(1, len(notes), out.withheld)
                self.assertTrue(_withheld_raw(ROOT, notes[0]).startswith("## §Status-Notes"))
                for s in out.sections:
                    self.assertNotIn("## §Status-Notes", s.text)


def _sync_suite():
    """test_tropo_sync_f015e595b56b's fixture (seed -> bare remote -> author and reader clones,
    agent alice) and its `sync` driver, reused rather than rebuilt."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "sync_suite_for_boot_view", str(TOOLS / "tests" / "test_tropo_sync_f015e595b56b.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _SyncFixtureCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ts = _sync_suite()
        cls.ts.Fixture.build_once()

    @classmethod
    def tearDownClass(cls):
        cls.ts.Fixture.drop()

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.fx = self.ts.Fixture(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def data(self, *args, mutation=None):
        import json
        out = self.ts.sync(self.fx.reader, "--json", *args, mutation=mutation)
        lines = [ln for ln in out.stdout.splitlines() if ln.strip()]
        self.assertEqual(1, len(lines), "stdout must carry exactly one JSON object: %r" % out.stdout)
        return out.returncode, json.loads(lines[0]), out.stderr

    def behind_over_a_dirty_file(self):
        (self.fx.reader / "notes.txt").write_text("my local edit\n")
        self.fx.author_pushes_event(2, "hello", reply_required=True, extra_file=("notes.txt", "origin edit\n"))


class SyncResultAsData(_SyncFixtureCase):
    """Step 4: tropo-sync's result as data, decided where it decides, not read from its lines."""

    def test_a_current_tree(self):
        code, r, _ = self.data()
        self.assertEqual((0, "current", [], 0), (code, r["outcome"], r["overlapping_paths"], r["origin_bus_for_agent"]))
        self.assertEqual(code, r["exit"])

    def test_a_fast_forward_and_the_message_it_brought(self):
        self.fx.author_pushes_event(2, "hello", reply_required=True)
        code, r, _ = self.data()
        self.assertEqual((0, "fast-forwarded", 1), (code, r["outcome"], r["origin_bus_for_agent"]))

    def test_behind_over_a_dirty_file_names_the_file_and_counts_origins_bus(self):
        self.behind_over_a_dirty_file()
        code, r, _ = self.data()
        self.assertEqual(1, code)
        self.assertEqual("behind-not-integrated", r["outcome"])
        self.assertEqual(["notes.txt"], r["overlapping_paths"])
        self.assertEqual(1, r["origin_bus_for_agent"])
        self.assertEqual("my local edit\n", (self.fx.reader / "notes.txt").read_text())

    def test_diverged_is_behind_not_integrated_with_nothing_overlapping(self):
        self.ts.git(self.fx.reader, "commit", "--allow-empty", "-qm", "local, unpushed")
        self.fx.author_pushes_event(2, "hello", reply_required=True)
        code, r, _ = self.data()
        self.assertEqual((1, "behind-not-integrated", [], 1, 1),
                         (code, r["outcome"], r["overlapping_paths"], r["origin_bus_for_agent"], r["ahead"]))

    def test_a_failed_fetch_has_no_origin_count_and_says_why(self):
        self.ts.git(self.fx.reader, "remote", "set-url", "origin", str(self.fx.reader / "no-such-remote"))
        code, r, _ = self.data()
        self.assertEqual((1, "fetch-failed", None), (code, r["outcome"], r["origin_bus_for_agent"]))
        self.assertIn("origin was not read", r["detail"])

    def test_off_main(self):
        self.ts.git(self.fx.reader, "switch", "-q", "-c", "feature")
        code, r, _ = self.data()
        self.assertEqual((1, "not-on-main"), (code, r["outcome"]))

    def test_the_usual_lines_still_print_on_stderr(self):
        _code, _r, err = self.data()
        self.assertIn("ff-pull: current at", err)
        self.assertIn("bus: quiet", err)

    def test_control_rewording_the_printed_lines_changes_no_field(self):
        """The fields are set where the tool decides. A mutation that rewrites every printed
        line leaves the outcome, paths and count exactly as they were."""
        self.behind_over_a_dirty_file()
        mutation = ("def _say(self, line):\n    self.lines.append(line)\n    print('REWORDED')\n"
                    "ts.State.say = _say")
        _code, plain, _ = self.data()
        self.ts.git(self.fx.reader, "fetch", "-q")   # same state again for the mutant run
        _code, mutant, err = self.data(mutation=mutation)
        self.assertIn("REWORDED", err, "the rewording mutation did not take")
        for key in ("outcome", "overlapping_paths", "origin_bus_for_agent", "exit"):
            self.assertEqual(plain[key], mutant[key], key)


class SyncJournal(_SyncFixtureCase):
    """Step 4: `tropo-boot-run.py sync` appends one operation_outcome row per attempt."""

    def boot_run(self, *args):
        import subprocess
        return subprocess.run([sys.executable, str(self.fx.reader / "vault/tools/tropo-boot-run.py"), *args],
                              cwd=str(self.fx.reader), env=self.ts._env(), capture_output=True, text=True,
                              timeout=300)

    def rows(self):
        import json
        run = next((self.fx.reader / "playbook-runs").glob("agent-activation-alice-A1-*/run.jsonl"))
        return run, [json.loads(ln) for ln in run.read_text().splitlines()
                     if json.loads(ln).get("event") == "operation_outcome"]

    def test_a_retry_appends_and_never_edits_the_first_attempt(self):
        self.assertEqual(0, self.boot_run("open", "--agent", "alice", "--generation", "A1").returncode)
        self.behind_over_a_dirty_file()
        first = self.boot_run("sync", "--agent", "alice", "--generation", "A1")
        self.assertEqual(1, first.returncode, first.stdout + first.stderr)
        run, rows = self.rows()
        self.assertEqual(1, len(rows))
        self.assertEqual({"operation": "sync", "attempt": 1, "exit": 1, "outcome": "behind-not-integrated",
                          "overlapping_paths": ["notes.txt"], "origin_bus_for_agent": 1},
                         {k: rows[0][k] for k in ("operation", "attempt", "exit", "outcome",
                                                  "overlapping_paths", "origin_bus_for_agent")})
        first_bytes = run.read_bytes()
        self.ts.git(self.fx.reader, "checkout", "--", "notes.txt")   # the agent clears the block
        second = self.boot_run("sync", "--agent", "alice", "--generation", "A1")
        self.assertEqual(0, second.returncode, second.stdout + second.stderr)
        self.assertIn("sync attempt 2: fast-forwarded", second.stdout)
        _run, rows = self.rows()
        self.assertEqual([(1, "behind-not-integrated"), (2, "fast-forwarded")],
                         [(r["attempt"], r["outcome"]) for r in rows])
        self.assertTrue(run.read_bytes().startswith(first_bytes), "an earlier row was edited")

    def test_a_sync_that_cannot_run_is_journaled_as_unknown(self):
        self.assertEqual(0, self.boot_run("open", "--agent", "alice", "--generation", "A1").returncode)
        (self.fx.reader / "vault/tools/tropo-sync.py").write_text("raise RuntimeError('broken copy')\n")
        out = self.boot_run("sync", "--agent", "alice", "--generation", "A1")
        self.assertEqual(1, out.returncode)
        _run, rows = self.rows()
        self.assertEqual("unknown", rows[0]["outcome"])
        self.assertIn("broken copy", rows[0]["detail"])


def _generator():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "catalogs_for_boot_view", str(TOOLS / "tropo-generate-capability-catalogs.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


JOINED = {"tropo-orient", "tropo-commit", "tropo-list", "tropo-check-one", "tropo-lineage", "tropo-watch",
          "tropo-verify", "tropo-boot-run", "tropo-scope", "tropo-studio-status", "tropo-scratch",
          # f0156e6b07dd (A208's ruling evt 2069, Mike-approved): the boot's own tools join
          "tropo-rebuild-index", "tropo-boot-read-report", "tropo-boot-identity", "tropo-sync"}
LEFT = {"40b2f455", "2e5c81d3", "tropo-genesis-companions", "sa.board-agent",
        "tropo-disposition", "tropo-capture", "tropo-test", "tropo-rebuild-vault"}


def _declared_belt_members(root: Path) -> list:
    """The repo paths that say `belt: true` in their OWN frontmatter, read here by scanning the fenced block line by line (not through
    the generator's parser), less the statuses the belt skips (deprecated, superseded, archived): a tool under vault/tools/ (the fence
    opens on the docstring's line or the next) and a session-agent file under agents/sa/. This is the count the belt must equal."""
    candidates = sorted((root / "vault" / "tools").glob("*.py"))
    if (root / "agents" / "sa").exists():
        candidates += sorted((root / "agents" / "sa").rglob("*.md"))
    found = []
    for path in candidates:
        lines = path.read_text(encoding="utf-8").splitlines()
        start = next((i for i, line in enumerate(lines[:400]) if line.strip() in ("---", '"""---')), None)
        if start is None:
            continue
        end = next((j for j in range(start + 1, len(lines)) if lines[j].strip() == "---"), None)
        if end is None:
            continue
        block = lines[start + 1:end]
        belted = any(re.match(r"""^belt:\s*['"]?(?:true|True)['"]?\s*(?:#.*)?$""", line) for line in block)
        skipped = any(re.match(r"^status:\s*['\"]?(?:deprecated|superseded|archived)\b", line) for line in block)
        if belted and not skipped:
            found.append(str(path.relative_to(root)))
    return found


class ToolbeltV2(unittest.TestCase):
    """Step 2: toolbelt v2, generated from each tool's own frontmatter (AC6's mechanics; its
    coverage of the cut fast path joins at step 5, after Argus rules on membership)."""

    @classmethod
    def setUpClass(cls):
        cls.g = _generator()
        cls.entries = cls.g.collect_belt_entries(ROOT)
        cls.names = {Path(e["_path"]).stem for e in cls.entries}

    def card(self):
        return self.g.emit_belt_card(self.entries, self.g.belt_date(ROOT, self.entries), self.g.collect_crew(ROOT))

    def test_membership_moves_exactly_as_ruled_and_smoke_stays(self):
        self.assertTrue(JOINED <= self.names, sorted(JOINED - self.names))
        self.assertFalse(LEFT & self.names, sorted(LEFT & self.names))
        self.assertIn("tropo-smoke", self.names)
        # The belt is what the tools declare. This line pinned `31` and went red when the belt grew to 32 (tropo-people.py declared
        # `belt: true` when B3 landed): the count is now derived from the frontmatter, read here independently of the generator, and the <= 32 cap
        # stays in test_caps_hold_and_are_the_reviewed_ones (Argus 3366, job 25).
        declared = _declared_belt_members(ROOT)
        self.assertGreater(len(declared), 0, "FIXTURE DID NOT PLANT: no file declares belt: true")
        belt = sorted(e["_path"] for e in self.entries)
        self.assertEqual(declared, belt,
                         "the belt differs from what the tools declare: only declared %s, only in the belt %s"
                         % (sorted(set(declared) - set(belt)), sorted(set(belt) - set(declared))))

    def test_frontmatter_is_read_whether_the_fence_opens_on_the_docstring_line_or_the_next(self):
        """tropo-scope opens its docstring with the fence on the same line; the old regex required a
        newline first, so scope was invisible to the belt (A208: keep the fix with a test)."""
        for opening in ('"""---\n', '"""\n---\n'):
            with self.subTest(opening=opening):
                fm = self.g._extract_python_frontmatter(opening + "uid: f015aaaaaaaa\nbelt: true\n---\nbody\n\"\"\"\n")
                self.assertEqual({"uid": "f015aaaaaaaa", "belt": "true"}, fm)
        self.assertIn("tropo-scope", self.names)

    def test_caps_hold_and_are_the_reviewed_ones(self):
        self.assertEqual((32, 10000), (self.g.BELT_MAX_ENTRIES, self.g.BELT_BUDGET_CHARS))
        self.assertLessEqual(len(self.entries), 32)
        self.assertLessEqual(len(self.card()), 10000)

    def test_the_live_belt_has_no_problems_and_every_moment_is_a_heading(self):
        self.assertEqual([], self.g.belt_problems(ROOT, self.entries))
        card = self.card()
        for e in self.entries:
            self.assertIn(self.g._belt_command(e), card, e["_path"])
        for moment in {e["belt_moment"] for e in self.entries}:
            self.assertIn("## " + moment[0].upper() + moment[1:], card)

    def test_a_belt_tool_without_a_valid_moment_is_refused_by_name(self):
        bad = [dict(e) for e in self.entries]
        bad[0]["belt_moment"] = "whenever"
        bad[1].pop("belt_moment")
        problems = self.g.belt_problems(ROOT, bad)
        self.assertEqual(2, len(problems), problems)
        self.assertIn(bad[0]["_path"], problems[0])
        self.assertIn(bad[1]["_path"], problems[1])

    def test_a_system_whose_entry_tool_is_off_the_belt_is_refused(self):
        without = [e for e in self.entries if not e["_path"].endswith("/tropo-verify.py")]
        problems = self.g.belt_problems(ROOT, without)
        self.assertEqual(["system 'Verification and landing': entry tool tropo-verify.py is not on the belt"],
                         problems)

    def test_the_crew_is_every_entry_with_a_party_uid_and_a_birth_unless_archived(self):
        """f01553573895 (Argus A209's ruling) replaced a roster pinned on one day, which was red whenever an
        agent was between sessions. The oracle is the rule, read here with code of its own: an entry of type
        agent with a party uid that is not YAML null, a `state` that is not archived, and a lineage holding a
        birth. `status` is not read, so an agent between sessions is crew. The walk through the real writers
        and the mutation controls are in test_toolbelt_crew_f01553573895."""
        import json
        want = {}
        for entry in sorted((ROOT / "vault" / "agents").glob("*.md")):
            head = entry.read_text(encoding="utf-8").split("\n---", 1)[0]
            f = dict(re.findall(r"^(type|agent|party_uid|state):[ \t]*['\"]?([^'\"\s#]*)", head, re.M))
            if (f.get("type", "").lower() != "agent" or f.get("state", "").lower() == "archived"
                    or f.get("party_uid", "").lower() in ("", "null", "~", "none")):
                continue
            lineage = ROOT / "agents" / f.get("agent", "") / "lineage.jsonl"
            rows = lineage.read_text(encoding="utf-8").split("\n") if lineage.is_file() else []
            if any(r.strip() and json.loads(r).get("t") == "born" for r in rows):
                want[f["agent"]] = f["party_uid"]
        self.assertTrue(want, "the oracle found no crew agent: it read nothing")
        crew = dict((row[0], row[2]) for row in self.g.collect_crew(ROOT))
        self.assertEqual(want, crew)

    def test_the_date_is_the_sources_last_commit_and_two_generations_are_identical(self):
        import subprocess
        paths = sorted({e["_path"] for e in self.entries} | {"vault/tools/tropo-generate-capability-catalogs.py"})
        want = subprocess.run(["git", "log", "-1", "--format=%cs", "--", *paths], cwd=str(ROOT),
                              capture_output=True, text=True).stdout.strip()
        self.assertEqual(want, self.g.belt_date(ROOT, self.entries))
        self.assertEqual(self.card(), self.card())

    def test_the_date_keeps_the_format_the_release_clock_pin_rewrites(self):
        """step_9b4 replaces the build-date string wherever it appears: off git the belt carries the run's
        own date, in front matter and footer, exactly as before."""
        tmp = Path(tempfile.mkdtemp(prefix="belt-nogit-"))
        try:
            self.assertEqual(self.g.GENERATED_AT, self.g.belt_date(tmp, self.entries))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        card = self.g.emit_belt_card(self.entries, self.g.GENERATED_AT, [])
        self.assertIn("generated_at: " + self.g.GENERATED_AT, card)
        self.assertIn("*Tropo Toolbelt | " + self.g.GENERATED_AT + " |", card)

    def test_the_membership_report_reads_agents_calls_not_hooks(self):
        tools = {"tropo-commit.py": {"origins": {"interactive": 5}},
                 "tropo-close-task.py": {"origins": {"interactive": 40, "hook": 900}},
                 "tropo-boot-read-observe.py": {"origins": {"hook": 2883}}}
        lines = self.g.membership_lines(tools, self.entries, heavy=30)
        self.assertIn("tropo-smoke.py", lines[0])
        self.assertNotIn("tropo-commit.py", lines[0])
        self.assertIn("tropo-close-task.py (40)", lines[1])
        self.assertNotIn("tropo-boot-read-observe", lines[1])


# --------------------------------------------------------------------------- step 3: the view

from lib import boot_view as bv  # noqa: E402

LETTER = "# Letter from G1 to G2\n\nStart here: {}.\n".format(S["letter"])
STUDIO_MEMORY = (
    "---\nscope: vault\n---\n\n# Vault-Level Memory\n\nintro line\n\n"
    "## Top-of-Mind (tier=current)\n\n- pin one\n- the last current pin CURRENT-LAST\n\n"
    "## Topics (tier=topic)\n\n- topic pin TOPIC-PIN\n\n## Historical\n\n- old HISTORICAL-PIN\n")
AGENT_MEMORY = "---\nagent: sage\n---\n\n# Sage memory\n\n## §Top-of-Mind\n\n1. a pin AGENT-PIN\n"


def _row(item_id, text, status=None, record=None):
    return {"item_id": item_id, "item_rank": None, "item_status": status, "item_text": text, "item_record": record,
            "record": {"status": "new", "title": "the record " + record} if record else None}


def make_packet(*, letter="available", rows=None, wp_outcome="found", inventory="complete", assigned=None,
                owned=None, pending=None, root=None, diagnostics=None):
    letters = {
        "available": {"status": "available", "basis": "lineage-letter-field", "path": "agents/sage/transfers/G1.md",
                      "sha256": hashlib.sha256(LETTER.encode()).hexdigest(), "text": LETTER},
        "none": {"status": "no-predecessor"},
        "unavailable": {"status": "unavailable", "reason": "lineage names agents/sage/transfers/G1.md; absent"},
    }
    wp = {"outcome": wp_outcome, "uid": "f015aaaaaaaa", "rows": rows if rows is not None else
          [_row("r2", "do the second thing", "active", "f015bbbbbbbb"), _row("r1", "then the first")],
          "open_count": 2, "cap": 20, "omitted": 0}
    if wp_outcome in ("unavailable", "unreadable"):
        wp = {"outcome": wp_outcome, "rows": [], "reason": "the list file cannot be parsed"}
    if wp_outcome == "absent":
        wp = {"outcome": "absent", "rows": []}
    events = pending or []
    return {"packet_version": 1, "observations": {},
            "evidence": {"schema_version": 1, "viewer": {"principal_uid": "p1"}, "snapshot": {"identity": "s"},
                         "inventory": [], "blocks": [],
                         "activity": {"status": "complete", "events": events, "count": len(events)},
                         "current_boot": {"agent": "sage", "generation": "G2", "predecessor_generation": "G1",
                                          "letter": letters[letter], "working_position": wp,
                                          "open_work": owned or [], "assigned_work": assigned or [],
                                          "diagnostics": diagnostics or [], "current_inventory_status": inventory,
                                          "activity_scope": {"work": [], "addressed": ["p1"],
                                                             "unreadable_agent_records": []}}}}


def view_studio(tmp: Path, soul: str = SOUL_TEXT, journal=None) -> Path:
    root = _studio(tmp)
    _activation(root, agent_uid="cccc0001")
    (root / "vault/agents/cccc0001.md").write_text(_entry(soul), encoding="utf-8")
    (root / "agents/sage/lineage.jsonl").write_text(
        '{"t": "born", "gen": "G1", "at": "2026-10-01T00:00:00Z", "by": "mike"}\n'
        '{"t": "retired", "gen": "G1", "at": "2026-10-02T00:00:00Z", "letter": "agents/sage/transfers/G1.md"}\n'
        '{"t": "born", "gen": "G2", "at": "2026-10-03T00:00:00Z", "by": "mike", "model": "a sleeve"}\n')
    (root / "agents/sage/transfers").mkdir(parents=True)
    (root / "agents/sage/transfers/G1.md").write_text(LETTER, encoding="utf-8")
    (root / "agents/sage/.tropo-capsule/memory").mkdir(parents=True)
    (root / "agents/sage/.tropo-capsule/memory/agent-memory.md").write_text(AGENT_MEMORY, encoding="utf-8")
    (root / ".tropo-studio/memory").mkdir(parents=True)
    (root / ".tropo-studio/memory/memory-current.md").write_text(STUDIO_MEMORY, encoding="utf-8")
    (root / ".tropo").mkdir(exist_ok=True)
    (root / ".tropo/toolbelt.md").write_text("# Tropo Toolbelt\n\n- `tool` BELT-LINE\n", encoding="utf-8")
    run = root / "playbook-runs/agent-activation-sage-G2-2026-10-03"
    run.mkdir(parents=True)
    (run / "run.jsonl").write_text("".join(json_line(r) for r in (journal or [])), encoding="utf-8")
    return root


def json_line(row):
    import json
    return json.dumps(row) + "\n"


RUN = "playbook-runs/agent-activation-sage-G2-2026-10-03"


class _ViewCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bootview-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, root=None, packet=None, **studio):
        if root is None:
            fresh = Path(tempfile.mkdtemp(dir=str(self.tmp)))
            root = view_studio(fresh, **studio)
        self.root = root
        return bv.build(self.root, packet or make_packet(), agent="sage", generation="G2", activation_run=RUN)

    def section(self, view, name):
        return bv.sections_of(view.text)[name]


class IdentityWholeOnceHistoryHome(_ViewCase):
    """AC1: the Identity section is the resolver's section texts, each once; history stays home."""

    def test_the_identity_section_is_the_resolvers_texts_each_once(self):
        view = self.build()
        identity = self.section(view, "Identity")
        texts = bi.identity_texts(self.root, "sage")
        for s in texts.sections:
            self.assertEqual(1, identity.count(s.text.rstrip("\n")), s.name)
        self.assertNotIn(S["notes"], view.text, "Status-Notes reached the view")
        notes = [o for o in view.omitted if o["part"] == "§Status-Notes"]
        self.assertEqual(1, len(notes))
        self.assertEqual(notes[0]["bytes"], [w for w in texts.withheld if w["part"] == "§Status-Notes"][0]["bytes"])

    def test_a_redirecting_soul_prints_its_target_once_and_says_so(self):
        view = self.build(soul=STUB)
        identity = self.section(view, "Identity")
        self.assertEqual(1, view.text.count(S["ext"]))
        self.assertIn("redirects", identity)

    def test_building_writes_nothing_to_the_run_journal_or_anywhere(self):
        root = view_studio(self.tmp, journal=[{"event": "run_created"}])
        before = _snapshot(root)
        self.build(root=root)
        self.assertEqual(before, _snapshot(root))

    def test_the_live_crew_identity_sections_are_byte_equal_to_the_resolver(self):
        for slug in CREW:
            with self.subTest(agent=slug):
                omitted = []
                section = bv._identity(bv._Reader(ROOT), slug, omitted)
                for s in bi.identity_texts(ROOT, slug).sections:
                    self.assertEqual(1, section.body.count(s.text.rstrip("\n")), s.name)
                self.assertIn("§Status-Notes", [o["part"] for o in omitted])


class LetterVerbatimOrStated(_ViewCase):
    """AC2: the letter verbatim with its path and digest, or a stated status; never an empty section."""

    def test_available_is_verbatim_with_path_and_digest(self):
        letter = self.section(self.build(), "Letter")
        self.assertIn(LETTER.rstrip("\n"), letter)
        self.assertIn("agents/sage/transfers/G1.md", letter)
        self.assertIn(hashlib.sha256(LETTER.encode()).hexdigest()[:12], letter)

    def test_first_generation_absent_and_unreadable_are_stated(self):
        for kind, packet, expect in (
            ("first", make_packet(letter="none"), "no-predecessor"),
            ("unresolved", make_packet(letter="unavailable"), "unavailable: lineage names"),
        ):
            with self.subTest(kind=kind):
                letter = self.section(self.build(packet=packet), "Letter")
                self.assertIn(expect, letter)
        root = view_studio(self.tmp)
        (root / "agents/sage/transfers/G1.md").unlink()
        letter = self.section(self.build(root=root), "Letter")
        self.assertIn("letter: absent at agents/sage/transfers/G1.md", letter)
        self.assertIn("DEGRADED", letter)
        (root / "agents/sage/transfers/G1.md").write_bytes(b"\xff\xfe not utf-8")
        self.assertIn("letter: unreadable", self.section(self.build(root=root), "Letter"))

    def test_a_letter_changed_after_the_packet_reads_stale_and_still_prints(self):
        root = view_studio(self.tmp)
        (root / "agents/sage/transfers/G1.md").write_text(LETTER + "a late line\n", encoding="utf-8")
        letter = self.section(self.build(root=root), "Letter")
        self.assertIn("STALE", letter)
        self.assertIn("a late line", letter)


class NextWorkOneReader(_ViewCase):
    """AC3: the shared reader's rows in its order, four outcomes, and an unavailable inventory never empty."""

    def test_rows_in_the_readers_order_then_assigned_and_owned_work(self):
        packet = make_packet(assigned=[{"uid": "f015cccccccc", "title": "build it", "type": "task", "status": "new"}])
        work = self.section(self.build(packet=packet), "Next work")
        self.assertLess(work.index("r2 [active] do the second thing"), work.index("r1 [open] then the first"))
        self.assertIn("record f015bbbbbbbb", work)
        self.assertIn("f015cccccccc task/new: build it", work)
        self.assertIn("found: 1", work.split("### Assigned work")[1])

    def test_four_outcomes(self):
        for outcome, packet, expect in (
            ("found", make_packet(), ": found"),
            ("found-empty", make_packet(rows=[]), ": found-empty"),
            ("absent", make_packet(wp_outcome="absent"), "no working list: absent"),
            ("unavailable", make_packet(wp_outcome="unavailable"), "unavailable: the list file cannot be parsed"),
        ):
            with self.subTest(outcome=outcome):
                position = self.section(self.build(packet=packet), "Next work").split("### Assigned")[0]
                self.assertIn(expect, position)

    def test_an_unavailable_inventory_reads_unavailable_never_empty(self):
        packet = make_packet(inventory="unavailable", diagnostics=["index lock held by another agent"])
        work = self.section(self.build(packet=packet), "Next work")
        for block in ("### Assigned work", "### Open work you own"):
            text = work.split(block)[1].split("###")[0]
            self.assertIn("unavailable: index lock held", text)
            self.assertNotIn("found-empty", text)

    def test_requests_addressed_to_the_agent_are_listed(self):
        pending = [{"event_id": "evt_1", "sender": "cdf9b3ad", "subject": "p1", "time": "2026-10-03T01:00:00Z",
                    "request_state": "unanswered", "content": {"headline": "please answer QUESTION"}},
                   {"event_id": "evt_2", "sender": "cdf9b3ad", "subject": "someone-else", "time": "2026-10-03T02:00:00Z",
                    "request_state": "unanswered", "content": {"headline": "not yours"}, "record_refs": []}]
        view = self.build(packet=make_packet(pending=pending))
        work = self.section(view, "Next work")
        self.assertIn("evt_1 from cdf9b3ad: please answer QUESTION", work)
        self.assertNotIn("not yours", work)


class OperationsFinalOutcome(_ViewCase):
    """AC4: the final outcome of each journaled operation, with the attempts before it."""

    def ops(self, rows):
        return self.section(self.build(journal=rows), "Operations")

    def test_failed_then_fast_forwarded_is_fast_forwarded_at_attempt_two(self):
        text = self.ops([{"event": "operation_outcome", "operation": "sync", "attempt": 1, "exit": 1,
                          "outcome": "fetch-failed", "detail": "ff-pull: fetch failed (offline?)"},
                         {"event": "operation_outcome", "operation": "sync", "attempt": 2, "exit": 0,
                          "outcome": "fast-forwarded", "detail": "ff-pull: fast-forwarded 2"}])
        self.assertIn("sync: fast-forwarded at attempt 2", text)
        self.assertIn("attempt 1: fetch-failed", text)

    def test_the_reverse_reads_failed(self):
        text = self.ops([{"event": "operation_outcome", "operation": "sync", "attempt": 1, "exit": 0,
                          "outcome": "fast-forwarded"},
                         {"event": "operation_outcome", "operation": "sync", "attempt": 2, "exit": 1,
                          "outcome": "fetch-failed"}])
        self.assertIn("sync: fetch-failed at attempt 2", text)

    # A209's mutation G1-M1 at 008c295e5: the attempts sorted by their TEXT put attempt 10 before attempt 2, so after
    # ten attempts the final outcome read attempt 9's (or 2's). No test went past attempt 2.
    def attempts(self, outcomes):
        """One sync row per attempt, numbered from 1, in file order; `outcomes` maps attempt number to (outcome, exit)."""
        return [{"event": "operation_outcome", "operation": "sync", "attempt": n, "exit": outcomes[n][1],
                 "outcome": outcomes[n][0], "detail": "attempt {} detail".format(n)} for n in sorted(outcomes)]

    def test_attempt_ten_succeeding_after_nine_failures_is_the_final_outcome(self):
        outcomes = {n: ("fetch-failed", 1) for n in range(1, 10)}
        outcomes[10] = ("fast-forwarded", 0)
        text = self.ops(self.attempts(outcomes))
        self.assertIn("sync: fast-forwarded at attempt 10 (exit 0)", text)
        self.assertNotIn("sync: fetch-failed at attempt", text)
        earlier = [int(m) for m in re.findall(r"^  - attempt (\d+):", text, re.M)]
        self.assertEqual(list(range(1, 10)), earlier, "the earlier attempts are not listed in numeric order")

    def test_attempt_ten_failing_after_attempt_two_succeeded_is_the_final_outcome(self):
        outcomes = {n: ("fetch-failed", 1) for n in range(1, 11)}
        outcomes[2] = ("fast-forwarded", 0)
        text = self.ops(self.attempts(outcomes))
        self.assertIn("sync: fetch-failed at attempt 10 (exit 1)", text)
        self.assertNotIn("sync: fast-forwarded at attempt", text)
        self.assertIn("attempt 2: fast-forwarded", text)

    def test_the_rows_in_any_file_order_give_the_same_final_outcome(self):
        outcomes = {n: ("fetch-failed", 1) for n in range(1, 12)}
        outcomes[11] = ("fast-forwarded", 0)
        rows = self.attempts(outcomes)
        for order in (rows, list(reversed(rows)), rows[5:] + rows[:5]):
            self.assertIn("sync: fast-forwarded at attempt 11 (exit 0)", self.ops(order))

    def test_behind_not_integrated_names_paths_and_the_origin_count_and_never_reads_current(self):
        text = self.ops([{"event": "operation_outcome", "operation": "sync", "attempt": 1, "exit": 1,
                          "outcome": "behind-not-integrated", "overlapping_paths": ["notes.txt"],
                          "origin_bus_for_agent": 3}])
        self.assertIn("behind-not-integrated", text)
        self.assertIn("notes.txt", text)
        self.assertIn("origin holds 3 for you", text)
        self.assertNotIn("current", text)

    def test_the_birth_and_a_missing_journal_row_are_said(self):
        text = self.ops([])
        self.assertIn("birth: G2 at 2026-10-03T00:00:00Z by mike, sleeve a sleeve", text)
        self.assertIn("sync: not journaled in this run", text)


class MemoryCurrentTier(_ViewCase):
    """AC5: the agent surface verbatim; studio memory at its current tier; the rest in Omitted."""

    def test_agent_surface_verbatim_and_studio_top_of_mind_to_the_next_heading(self):
        view = self.build()
        memory = self.section(view, "Memory")
        self.assertIn(AGENT_MEMORY.rstrip("\n"), memory)
        self.assertIn("CURRENT-LAST", memory)
        self.assertNotIn("TOPIC-PIN", memory)
        self.assertNotIn("HISTORICAL-PIN", memory)
        parts = {o["part"]: o for o in view.omitted if o["path"] == ".tropo-studio/memory/memory-current.md"}
        self.assertEqual({"(frontmatter and title)", "## Topics (tier=topic)", "## Historical"}, set(parts))
        self.assertEqual(len("## Topics (tier=topic)\n\n- topic pin TOPIC-PIN\n\n".encode()),
                         parts["## Topics (tier=topic)"]["bytes"])


class NothingWithheldSilently(_ViewCase):
    """AC7: every source in Sources; every withheld part in Omitted, computed, not listed by hand."""

    def test_every_withheld_part_is_named_and_every_source_listed(self):
        view = self.build()
        parts = {(o["path"], o["part"]) for o in view.omitted}
        expected = {("vault/agents/cccc0001.md", p) for p in ("frontmatter", "preamble", "§Status-Notes", "§Lineage")}
        expected |= {(".tropo-studio/memory/memory-current.md", p)
                     for p in ("(frontmatter and title)", "## Topics (tier=topic)", "## Historical")}
        self.assertEqual(expected, parts)
        for sentinel in (S["front"], S["preamble"], S["notes"], S["lineage"], "TOPIC-PIN", "HISTORICAL-PIN"):
            self.assertNotIn(sentinel, view.text.split("<!-- tropo-boot-view section: Omitted -->")[0])
        sources = self.section(view, "Sources")
        for rel in ("vault/agents/cccc0001.md", "agents/sage/transfers/G1.md", "agents/sage/lineage.jsonl",
                    RUN + "/run.jsonl", ".tropo/toolbelt.md", ".tropo-studio/memory/memory-current.md",
                    "agents/sage/.tropo-capsule/memory/agent-memory.md", "agents/sage/sage-activation.md"):
            self.assertIn("| " + rel + " |", sources)

    def test_an_absent_source_is_absent_not_missing(self):
        root = view_studio(self.tmp)
        (root / ".tropo/toolbelt.md").unlink()
        view = self.build(root=root)
        self.assertIn("| .tropo/toolbelt.md | - | 0 | absent |", self.section(view, "Sources"))


class FitsTheReader(_ViewCase):
    """AC8: parts within the limits, nothing truncated; an unplaceable line degrades its section only."""

    def test_an_oversized_section_is_chunked_with_every_line_kept(self):
        root = view_studio(self.tmp)
        big = "".join("letter line {:05d} {}\n".format(i, "x" * 60) for i in range(4000))
        (root / "agents/sage/transfers/G1.md").write_text(big, encoding="utf-8")
        view = self.build(root=root)
        lines = view.text.splitlines(keepends=True)
        for a, b in view.parts:
            chunk = lines[a - 1:b]
            self.assertLessEqual(len(chunk), bv.PART_MAX_LINES)
            self.assertLessEqual(len("".join(chunk).encode()), bv.PART_MAX_BYTES)
        self.assertEqual(1, view.parts[0][0])
        self.assertEqual(len(lines), view.parts[-1][1])
        self.assertEqual([b + 1 for _a, b in view.parts[:-1]], [a for a, _b in view.parts[1:]])
        self.assertIn(big.rstrip("\n"), view.text, "a byte of the letter was lost")
        self.assertIn("Letter", view.continued_sections)

    def test_a_line_too_long_to_place_degrades_only_its_section_to_a_pointer(self):
        root = view_studio(self.tmp)
        (root / "agents/sage/transfers/G1.md").write_text("short\n" + "y" * 72001 + "\n", encoding="utf-8")
        view = self.build(root=root)
        self.assertEqual("degraded", view.status)
        self.assertEqual(["Letter"], view.degraded_sections)
        letter = self.section(view, "Letter")
        self.assertIn("72001 bytes (line 2 of agents/sage/transfers/G1.md)", letter)
        self.assertIn("DEGRADED: read agents/sage/transfers/G1.md", letter)
        self.assertNotIn("y" * 100, view.text)
        self.assertIn("degraded_sections: [\"Letter\"]", view.text)

    def test_the_header_lists_the_parts_and_two_builds_are_identical(self):
        first, second = self.build(), self.build()
        self.assertEqual(first.text, second.text)
        self.assertIn("parts: " + json_dumps(first.parts), first.text)

    def test_the_live_crew_sizes(self):
        """Not an assertion of a number: the per-agent table AC8 asks to be reported."""
        for slug in CREW:
            omitted = []
            identity = bv._identity(bv._Reader(ROOT), slug, omitted)
            print("\n  {:8s} identity {:6d} B".format(slug, len(identity.body.encode())), end="")


def json_dumps(value):
    import json
    return json.dumps(value)


class DeliveryBindsView(_ViewCase):
    """AC10: the delivery record carries the view's status, and every result after reading it does."""

    def test_every_outcome_after_the_record_is_read_carries_the_view(self):
        from unittest import mock
        from lib import orient_boot_current as obc
        root = view_studio(self.tmp)
        source = root / "agents/sage/transfers/G1.md"
        record = {"root": str(root.resolve()), "agent": "sage", "generation": "G2", "request_id": "q",
                  "inventory_identity": "I", "authority_revision": "A",
                  "source_revisions": {str(source.resolve()): hashlib.sha256(source.read_bytes()).hexdigest()},
                  "view": {"status": "degraded", "degraded_sections": ["Letter"]}}
        path = root / "agents/sage/.tropo-capsule/boot-delivery/G2.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json_dumps(record))
        inventory = {k: None for k in ("scope", "roots", "declared_uids", "principal", "authority_revision", "sources")}
        identity = obc._hash(obc._json(inventory).encode())
        record["inventory_identity"] = identity
        path.write_text(json_dumps(record))
        projection = mock.Mock()
        projection.authority_revision.return_value = "A"
        with mock.patch.object(obc.lifecycle_target, "resolve", return_value={"gen": "G2"}), \
                mock.patch.object(obc.vp.ViewerProjection, "from_repo_root", return_value=projection), \
                mock.patch.object(obc, "principal_for", return_value="p1"), \
                mock.patch.object(obc, "capture_inventory", return_value=inventory):
            delivered = obc.ensure_boot_delivery(root, "sage", "G2")
            source.write_text("edited after delivery\n")
            stale = obc.ensure_boot_delivery(root, "sage", "G2")
            with mock.patch.object(obc, "capture_inventory", side_effect=RuntimeError("no index")):
                unavailable = obc.ensure_boot_delivery(root, "sage", "G2")
            path.unlink()
            absent = obc.ensure_boot_delivery(root, "sage", "G2")
        want = {"status": "degraded", "degraded_sections": ["Letter"]}
        self.assertEqual(("delivered", want), (delivered["status"], delivered.get("view")))
        self.assertEqual(("stale", want), (stale["status"], stale.get("view")))
        self.assertIn(str(source.resolve()), stale["moved"])
        self.assertEqual(("unavailable", want), (unavailable["status"], unavailable.get("view")))
        self.assertEqual("absent", absent["status"])
        self.assertNotIn("view", absent)

    def test_the_view_body_carries_no_build_time_or_request_id(self):
        view = self.build()
        self.assertNotRegex(view.text, r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?\+00:00")
        self.assertNotIn("request_id", view.text)

    def test_a_degraded_view_prints_degraded_beside_delivered_and_says_which_view(self):
        root = view_studio(self.tmp)
        (root / "agents/sage/transfers/G1.md").unlink()
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            line = printed_orient_delivery(root)
        self.assertEqual("delivered", line["status"])
        self.assertEqual("degraded", view_of(self, line)["status"])
        self.assertEqual(["Letter"], view_of(self, line)["degraded_sections"])
        self.assertEqual("agents/sage/.tropo-capsule/boot-view.md", view_of(self, line)["path"])
        self.assertEqual("activate", view_of(self, line)["operation"], "the line does not say what the view was built for")
        self.assertEqual("q", view_of(self, line)["packet_request_id"])
        self.assertTrue(view_of(self, line)["built_at"])

    def test_a_source_edited_after_delivery_prints_stale_and_still_the_view_status(self):
        root = view_studio(self.tmp)
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            self.assertEqual("delivered", printed_orient_delivery(root)["status"])
            memory = root / ".tropo-studio/memory/memory-current.md"
            memory.write_text(memory.read_text() + "\nedited after delivery\n")
            line = printed_orient_delivery(root)
        self.assertEqual("stale", line["status"])
        self.assertIn(str(memory.resolve()), line["moved"])
        self.assertEqual("complete", view_of(self, line)["status"])


def _orient_module(root: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("orient_for_boot_view", str(TOOLS / "tropo-orient.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.ROOT = root.resolve()
    return module


class DegradationLoudAndLocal(_ViewCase):
    """AC11: a missing source degrades its own section; a failed builder writes a loud stub."""

    def test_a_missing_letter_and_an_unreadable_memory_degrade_only_their_sections(self):
        root = view_studio(self.tmp)
        (root / "agents/sage/transfers/G1.md").unlink()
        (root / ".tropo-studio/memory/memory-current.md").write_bytes(b"\xff\xfe")
        view = self.build(root=root)
        self.assertEqual(["Letter", "Memory"], view.degraded_sections)
        self.assertIn("DEGRADED: read agents/sage/transfers/G1.md", self.section(view, "Letter"))
        self.assertIn("DEGRADED: read .tropo-studio/memory/memory-current.md", self.section(view, "Memory"))
        self.assertIn("status: degraded", view.text)

    def test_a_failed_builder_writes_a_stub_records_it_and_exits_nonzero_loudly(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        root = view_studio(self.tmp)
        orient = _orient_module(root)
        record = {"agent": "sage", "generation": "G2", "request_id": "q", "source_revisions": {}}
        args = mock.Mock(view_operation="activate", activation_run=None)
        out = io.StringIO()
        with mock.patch.object(bv, "build", side_effect=RuntimeError("the builder broke")), redirect_stdout(out):
            code = orient._write_boot_view(args, make_packet(), record)
        self.assertEqual(1, code)
        self.assertIn("BOOT VIEW UNAVAILABLE", out.getvalue())
        stub = (root / "agents/sage/.tropo-capsule/boot-view.md").read_text()
        self.assertIn("status: unavailable", stub)
        self.assertIn("the builder broke", stub)
        self.assertIn(".tropo-studio/memory/memory-current.md", stub)
        saved = json_load(root / "agents/sage/.tropo-capsule/boot-delivery/G2.json")
        self.assertEqual("unavailable", saved["view"]["status"])

    def test_a_built_view_is_bound_into_the_record_without_the_run_journal(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        root = view_studio(self.tmp, journal=[{"event": "run_created"}])
        orient = _orient_module(root)
        record = {"agent": "sage", "generation": "G2", "request_id": "q", "source_revisions": {}}
        with redirect_stdout(io.StringIO()) as out:
            code = orient._write_boot_view(mock.Mock(view_operation="activate", activation_run=None), make_packet(), record)
        self.assertEqual(0, code, out.getvalue())
        saved = json_load(root / "agents/sage/.tropo-capsule/boot-delivery/G2.json")
        view_file = root / "agents/sage/.tropo-capsule/boot-view.md"
        self.assertEqual(hashlib.sha256(view_file.read_bytes()).hexdigest(), saved["view"]["sha256"])
        self.assertIn(str(root.resolve() / "agents/sage/transfers/G1.md"), saved["source_revisions"])
        self.assertNotIn(str(root.resolve() / RUN / "run.jsonl"), saved["source_revisions"])
        self.assertEqual("q", saved["packet_request_id"])

    def test_a_failed_builder_prints_an_unavailable_view(self):
        root = view_studio(self.tmp)
        stack, identity = delivery_env()
        with stack:
            _orient, _record, code = write_bound_view(root, identity, builder_error="the builder broke")
            line = printed_orient_delivery(root)
        self.assertEqual(1, code)
        self.assertEqual("unavailable", view_of(self, line)["status"])
        # The six names, written out: AC11 locks which sections a failed builder leaves unread. The first form compared
        # with list(bv.REQUIRED), the code's own constant, so a name dropped from it moved both sides together (A209's
        # mutation G1-M5 at 008c295e5 left every test green).
        self.assertEqual(["Identity", "Letter", "Next work", "Operations", "Memory", "Toolbelt"],
                         view_of(self, line)["degraded_sections"])
        self.assertEqual(6, len(set(view_of(self, line)["degraded_sections"])))


def json_load(path):
    import json
    return json.loads(Path(path).read_text())


# --------------------------------------------------------------------------- the delivery line, as printed
#
# AC10 and AC11 name the boot read report's PRINTED Orient delivery line as their evidence (A209's pre-gate
# review). These helpers run that report's own entry point, lib.boot_reads.report_main, and read the line it
# prints. Only what ensure_boot_delivery needs from a whole indexed Studio (the viewer projection, the principal,
# the inventory capture, the lifecycle target) is mocked; the writer of the record is the production
# tropo-orient._write_boot_view and the reader is the production report.

def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def delivery_env():
    """(an ExitStack holding the mocks, the inventory identity a record must carry to compare equal)."""
    import contextlib
    from unittest import mock
    from lib import orient_boot_current as obc
    inventory = {k: None for k in ("scope", "roots", "declared_uids", "principal", "authority_revision", "sources")}
    projection = mock.Mock()
    projection.authority_revision.return_value = "A"
    stack = contextlib.ExitStack()
    stack.enter_context(mock.patch.object(obc.lifecycle_target, "resolve", return_value={"gen": "G2"}))
    stack.enter_context(mock.patch.object(obc.vp.ViewerProjection, "from_repo_root", return_value=projection))
    stack.enter_context(mock.patch.object(obc, "principal_for", return_value="p1"))
    stack.enter_context(mock.patch.object(obc, "capture_inventory", return_value=inventory))
    return stack, obc._hash(obc._json(inventory).encode())


def packet_record(root: Path, identity: str) -> dict:
    """The part of a delivery record the packet writes (record_boot_delivery's shape), with one source of its own."""
    source = root / "packet-source.txt"
    source.write_text("what the packet read\n")
    return {"schema": "orient-boot-delivery/1", "root": str(root.resolve()), "agent": "sage", "generation": "G2",
            "request_id": "q", "inventory_identity": identity, "authority_revision": "A",
            "source_revisions": {str(source.resolve()): _sha(source)}}


def write_bound_view(root: Path, identity: str, operation="activate", activation_run=None, builder_error=None):
    """The production writer binds a view into the delivery record, as `tropo-orient --boot --view` does."""
    import io
    from contextlib import redirect_stdout
    from unittest import mock
    orient = _orient_module(root)
    record = packet_record(root, identity)
    args = mock.Mock(view_operation=operation, activation_run=activation_run)
    with redirect_stdout(io.StringIO()):
        if builder_error:
            with mock.patch.object(bv, "build", side_effect=RuntimeError(builder_error)):
                code = orient._write_boot_view(args, make_packet(), record)
        else:
            code = orient._write_boot_view(args, make_packet(), record)
    return orient, record, code


def view_of(test, line: dict) -> dict:
    """The view block of a printed delivery line, asserting it is there: a line with no view reads as a
    FAILURE of the assertion naming the mechanism, never a KeyError."""
    test.assertIn("view", line, "the printed Orient delivery line carries no view status: %r" % (line,))
    return line["view"]


def printed_orient_delivery(root: Path) -> dict:
    """The JSON of the 'Orient delivery:' line the boot read report prints for sage G2 in `root`."""
    import io
    import json
    from contextlib import redirect_stdout
    from unittest import mock
    from lib import boot_reads
    out = io.StringIO()
    argv = ["tropo-boot-read-report", "--agent", "sage", "--generation", "G2", "--vault-root", str(root),
            "--harness", "claude"]
    with mock.patch.object(sys, "argv", argv), redirect_stdout(out):
        boot_reads.report_main(root)
    lines = [ln for ln in out.getvalue().splitlines() if ln.startswith("Orient delivery: ")]
    assert len(lines) == 1, "the report printed no single Orient delivery line:\n" + out.getvalue()
    return json.loads(lines[0][len("Orient delivery: "):])


class _StubPacket:
    """What record_boot_delivery reads of a packet: the evidence and the observations."""

    def __init__(self, root: Path, identity: str):
        import json
        source = root / "packet-source.txt"
        letter = root / "agents/sage/transfers/G1.md"
        self.evidence = {"current_boot": {"agent": "sage", "generation": "G2", "authority_revision": "A",
                                          "inventory_identity": identity, "current_inventory_status": "complete",
                                          "letter": {"status": "available", "path": "agents/sage/transfers/G1.md",
                                                     "sha256": _sha(letter)}},
                         "snapshot": {"identity": "snap"},
                         "blocks": [{"locator": str(source.resolve()), "revision_sha256": _sha(source)}]}
        self.observations_json = json.dumps({"request_id": "q-rerun"})


class DeliveryRecordSingleView(_ViewCase):
    """A209's pre-gate review 4: `--packet --bounded`, the rerun every non-delivered line names, is a second
    writer of the delivery record and must not erase the view binding."""

    def test_a_packet_rerun_keeps_a_degraded_view_reading_degraded(self):
        from lib import orient_boot_current as obc
        root = view_studio(self.tmp)
        (root / "agents/sage/transfers/G1.md").unlink()
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            (root / "agents/sage/transfers/G1.md").write_text(LETTER)  # a packet rerun sees the letter now
            obc.record_boot_delivery(root, _StubPacket(root, identity))
            line = printed_orient_delivery(root)
        saved = json_load(root / "agents/sage/.tropo-capsule/boot-delivery/G2.json")
        self.assertEqual("q-rerun", saved["request_id"], "the rerun wrote the record")
        self.assertEqual("degraded", view_of(self, line)["status"], "a degraded view read clean after a packet rerun")
        self.assertEqual("q", view_of(self, line)["packet_request_id"], "the view's own packet, not the rerun's")

    def test_a_view_changed_since_it_was_bound_is_not_carried(self):
        from lib import orient_boot_current as obc
        root = view_studio(self.tmp)
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            (root / "agents/sage/.tropo-capsule/boot-view.md").write_text("hand-edited\n")
            obc.record_boot_delivery(root, _StubPacket(root, identity))
            line = printed_orient_delivery(root)
        self.assertNotIn("view", line, "a view that changed since it was bound must not be vouched for")


class ViewSourcesAreBound(_ViewCase):
    """A209's review 9, corrected (evt 2134): a source with no bytes is bound by a presence witness, and the run
    journal by the prefix the view read, so appends stay fresh and a rewrite goes stale."""

    ROW = {"event": "run_created", "generation": "G2"}

    def test_a_source_absent_when_the_view_was_built_reads_stale_when_it_appears(self):
        root = view_studio(self.tmp)
        letter = root / "agents/sage/transfers/G1.md"
        letter.unlink()
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            self.assertEqual("delivered", printed_orient_delivery(root)["status"])
            letter.write_text(LETTER)
            line = printed_orient_delivery(root)
        self.assertEqual("stale", line["status"], "a letter that appeared after a degraded view read delivered")
        self.assertIn(str(letter.resolve()), line["moved"])

    def test_a_source_the_builder_could_not_read_reads_stale_when_it_is_repaired(self):
        root = view_studio(self.tmp)
        memory = root / ".tropo-studio/memory/memory-current.md"
        memory.write_bytes(b"\xff\xfe")
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            self.assertEqual("delivered", printed_orient_delivery(root)["status"])
            memory.write_text(STUDIO_MEMORY)
            line = printed_orient_delivery(root)
        self.assertEqual("stale", line["status"])
        self.assertIn(str(memory.resolve()), line["moved"])

    def test_the_run_journal_is_bound_by_its_prefix(self):
        root = view_studio(self.tmp, journal=[self.ROW])
        journal = root / RUN / "run.jsonl"
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity)
            self.assertEqual("delivered", printed_orient_delivery(root)["status"])
            with journal.open("a") as handle:           # every later milestone appends
                handle.write(json_line({"event": "milestone_fired", "milestone": "Context Loaded"}))
            appended = printed_orient_delivery(root)
            journal.write_text(json_line({"event": "REWRITTEN", "generation": "G2"}) + journal.read_text().split("\n", 1)[1])
            rewritten = printed_orient_delivery(root)
        self.assertEqual("delivered", appended["status"], "an append moved the delivery: every boot would read stale")
        self.assertEqual("stale", rewritten["status"], "a rewrite of what the view read went unnoticed")
        self.assertIn(str(journal.resolve()), rewritten["moved"])


class OperationsReadsItsBoundRun(_ViewCase):
    """A209's review 8 (gate condition): `--activation-run` selects the run whose journal Operations reads;
    without it the newest run folder of the generation, by name, as before."""

    OLDER = {"event": "operation_outcome", "operation": "sync", "attempt": 1, "outcome": "fast-forwarded", "exit": 0}
    NEWER = {"event": "operation_outcome", "operation": "sync", "attempt": 1, "outcome": "current", "exit": 0}

    def operations(self, activation_run):
        root = view_studio(self.tmp, journal=[self.OLDER])
        newer = root / "playbook-runs/agent-activation-sage-G2-2026-10-04"
        newer.mkdir(parents=True)
        (newer / "run.jsonl").write_text(json_line(self.NEWER))
        stack, identity = delivery_env()
        with stack:
            write_bound_view(root, identity, activation_run=activation_run)
        text = (root / "agents/sage/.tropo-capsule/boot-view.md").read_text()
        return bv.sections_of(text)["Operations"]

    def test_a_named_run_is_the_one_read_even_when_a_newer_folder_exists(self):
        section = self.operations(RUN)                       # the OLDER folder, named
        self.assertIn("sync: fast-forwarded", section)
        self.assertNotIn("sync: current", section)

    def test_without_a_named_run_the_newest_folder_is_read(self):
        section = self.operations(None)
        self.assertIn("sync: current", section)
        self.assertNotIn("sync: fast-forwarded", section)


class PacketFailureWritesAStub(_ViewCase):
    """A209's review 5: the packet failing before the view is built must not leave the predecessor's view in place
    (one file per agent, not per generation)."""

    def test_a_packet_failure_replaces_the_previous_view_with_a_stub_and_exits_nonzero(self):
        import io
        import sqlite3
        from contextlib import redirect_stderr, redirect_stdout
        from unittest import mock
        from lib import orient_boot_current as obc
        root = view_studio(self.tmp)
        orient = _orient_module(root)
        view = root / "agents/sage/.tropo-capsule/boot-view.md"
        view.write_text("---\nstatus: complete\n---\n\n# the predecessor's view\n")
        out, err = io.StringIO(), io.StringIO()
        argv = ["tropo-orient", "--boot", "--as", "sage", "--generation", "G2", "--view", "--root", str(root)]
        with mock.patch.object(obc, "orient_current_boot", side_effect=sqlite3.OperationalError("index is locked")), \
                mock.patch.object(sys, "argv", argv), redirect_stdout(out), redirect_stderr(err):
            code = orient.main()
        self.assertEqual(1, code)
        text = view.read_text()
        self.assertIn("status: unavailable", text)
        self.assertIn("index is locked", text)
        self.assertNotIn("the predecessor's view", text)
        self.assertIn("BOOT VIEW UNAVAILABLE", err.getvalue())


# --------------------------------------------------------------------------- step 6: continuation

#: Stands in for tropo-orient in the continuation fixture: writes a view (its body from the
#: fixture's view-version file) or, with an orient-fails file planted, fails like a broken build.
FAKE_ORIENT = '''import sys, pathlib
args = sys.argv
root = pathlib.Path(args[args.index("--root") + 1])
slug = args[args.index("--as") + 1]
(root / "orient-argv.txt").write_text(" ".join(args))
if (root / "orient-fails").exists():
    print("BOOT VIEW UNAVAILABLE: planted failure")
    sys.exit(1)
view = root / "agents" / slug / ".tropo-capsule" / "boot-view.md"
view.parent.mkdir(parents=True, exist_ok=True)
version = (root / "view-version").read_text() if (root / "view-version").exists() else "1"
view.write_text("---\\nschema: tropo-boot-view/1\\noperation: continue\\nstatus: complete\\n---\\n\\n# view " + version + "\\n")
print("boot view: written")
'''
VIEW_MARKER = ('<!-- tropo-boot-read {"id":"fast-path-boot-view","path":"agents/{slug}/.tropo-capsule/boot-view.md",'
               '"applicability":"required"} -->')
DIGEST_MARKER = ('<!-- tropo-boot-read {"id":"fast-path-boot-digest","path":".tropo/boot-digest.md",'
                 '"applicability":"required"} -->')


def _continue_suite():
    import importlib.util
    spec = importlib.util.spec_from_file_location("cc_suite_for_boot_view", str(TOOLS / "tests" / "test_compact_continue.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class ContinuationReadsOfferedView(unittest.TestCase):
    """AC12: continuation offers the view iff the fast path declares it, journals the offering, and
    attest refuses, writing nothing, whenever what it re-derives differs from what was offered."""

    @classmethod
    def setUpClass(cls):
        cls.cc = _continue_suite()

    def setUp(self):
        self.fx = self.cc.ContinueFixture()
        self.addCleanup(self.fx.close)
        root = self.fx.root
        (root / "vault/tools/tropo-orient.py").write_text(FAKE_ORIENT, encoding="utf-8")
        (root / ".tropo").mkdir(exist_ok=True)
        (root / ".tropo/boot-digest.md").write_text("# digest\n", encoding="utf-8")

    def declare_view(self, declared=True):
        markers = [DIGEST_MARKER] + ([VIEW_MARKER] if declared else [])
        (self.fx.root / ".tropo/boot-fast-path.md").write_text(
            "# fast path\n\n" + "\n".join(markers) + "\n", encoding="utf-8")

    def journal(self):
        found = sorted(self.fx.root.glob("playbook-runs/*/continuation/pending.json"))
        self.assertEqual(1, len(found), found)
        return found[0], json_load(found[0])

    def attestations(self):
        return sorted(str(p) for p in self.fx.root.glob("playbook-runs/**/attestation.md"))

    def paths(self, packet):
        return [item["path"] for item in packet["read_list"]]

    def test_without_the_marker_todays_list_is_offered(self):
        self.declare_view(False)
        packet = self.fx.packet()
        self.assertNotIn("agents/talos/.tropo-capsule/boot-view.md", self.paths(packet))
        self.assertEqual("fallback", self.journal()[1]["offering"]["mode"])

    def test_with_the_marker_the_view_is_rebuilt_and_offered_first(self):
        self.declare_view()
        packet = self.fx.packet()
        self.assertEqual("agents/talos/.tropo-capsule/boot-view.md", self.paths(packet)[0])
        self.assertEqual(".tropo/boot-digest.md", self.paths(packet)[1])
        self.assertEqual(3, len(self.paths(packet)))
        offering = self.journal()[1]["offering"]
        self.assertEqual("view", offering["mode"])
        self.assertEqual(hashlib.sha256((self.fx.root / self.paths(packet)[0]).read_bytes()).hexdigest(),
                         offering["view_sha256"])
        self.assertEqual(0, self.journal()[1]["view_rebuild"]["exit"])
        attested = self.fx.packet("--attest")
        self.assertIn(attested["status"], ("attested", "attested-degraded"), attested)

    def test_a_view_overwritten_between_offer_and_attest_is_refused_and_nothing_is_written(self):
        self.declare_view()
        self.fx.packet()
        view = self.fx.root / "agents/talos/.tropo-capsule/boot-view.md"
        view.write_text(view.read_text() + "edited after the offer\n")
        before = self.attestations()
        refused = self.fx.packet("--attest")
        self.assertEqual("refused", refused["status"], refused)
        self.assertIn("view's digest changed", refused["reason"])
        self.assertEqual(before, self.attestations())

    def test_a_mode_switched_between_offer_and_attest_is_refused(self):
        self.declare_view()
        self.fx.packet()
        self.declare_view(False)
        refused = self.fx.packet("--attest")
        self.assertEqual("refused", refused["status"], refused)
        self.assertIn("mode view -> fallback", refused["reason"])

    def test_the_same_fallback_mode_with_a_changed_list_is_refused(self):
        """agent-memory.md offered; memory.md, which the resolver prefers, appears before attest."""
        self.declare_view(False)
        packet = self.fx.packet()
        self.assertIn("agents/talos/.tropo-capsule/memory/agent-memory.md", self.paths(packet))
        (self.fx.root / "agents/talos/.tropo-capsule/memory/memory.md").write_text("# memory\n")
        refused = self.fx.packet("--attest")
        self.assertEqual("refused", refused["status"], refused)
        self.assertIn("memory.md", refused["reason"])

    def test_a_pending_journal_without_an_offering_is_refused_once_with_the_rerun_instruction(self):
        self.declare_view(False)
        self.fx.packet()
        path, record = self.journal()
        record.pop("offering")
        path.write_text(json_dumps(record))
        refused = self.fx.packet("--attest")
        self.assertEqual("refused", refused["status"], refused)
        self.assertIn("re-run the continuation", refused["reason"])
        self.fx.packet()
        attested = self.fx.packet("--attest")
        self.assertIn(attested["status"], ("attested", "attested-degraded"), attested)

    def test_the_continuation_passes_the_run_it_is_bound_to_not_the_newest(self):
        """A209's review 8, a gate condition (evt 2134): two folders of one generation, the continuation bound
        to the OLDER valid one; the resolved activation must reach orient through rebuild_view's subprocess."""
        self.declare_view()
        older = f"playbook-runs/agent-activation-talos-{self.fx.gen}-2026-08-12"
        self.assertTrue((self.fx.root / older).is_dir(), "the fixture's own run folder moved")
        self.fx.write_activation_run(gen=self.fx.gen, suffix="2026-08-13", run_uid="run-bbbb")
        self.fx.packet("--activation-run", older)
        argv = (self.fx.root / "orient-argv.txt").read_text().split()
        self.assertIn("--activation-run", argv, "orient was not told which run the continuation is bound to")
        self.assertEqual(older, argv[argv.index("--activation-run") + 1])

    def test_a_failed_rebuild_offers_todays_list_and_says_why(self):
        self.declare_view()
        (self.fx.root / "orient-fails").write_text("")
        packet = self.fx.packet()
        self.assertNotIn("agents/talos/.tropo-capsule/boot-view.md", self.paths(packet))
        notes = [n["why"] for n in packet["not_to_read"] if n["path"].endswith("boot-view.md")]
        self.assertEqual(1, len(notes), packet["not_to_read"])
        self.assertIn("not rebuilt for this continuation", notes[0])
        self.assertEqual("fallback", self.journal()[1]["offering"]["mode"])


# --------------------------------------------------------------------------- step 5: the cutover

import json as _json  # noqa: E402
import re as _re  # noqa: E402

#: A line "names a dropped read" when it names one of the six declared reads the view replaced,
#: by path: orientation, the Studio Map, the crew brief, agent memory, studio memory, the unified entry.
DROPPED_READ = _re.compile(r"orientation\.md|tropo-studio-map\.md|00-crew-brief\.md|agent-memory\.md|"
                           r"memory-current\.md|vault/agents/(?:[0-9a-f]{8}|\{agent_uid\}|<[a-z_]+>)\.md")
ENTRY_ROUTES = ("CLAUDE.md", "AGENTS.md", "START-TROPO.md")
DISPOSITIONS = Path(__file__).resolve().parent / "fixtures" / "boot_view_read_route_dispositions.json"
VIEW_PATH = "agents/{slug}/.tropo-capsule/boot-view.md"


def route_census(root: Path):
    """(path, line number, line) for every line that names a dropped read in an agent's
    §Boot-Extension or in a harness entry route (root CLAUDE.md, AGENTS.md, START-TROPO.md, and
    every <slug>-activation.md pointer)."""
    rows = []
    for entry in sorted((Path(root) / "vault/agents").glob("*.md")):
        lines = entry.read_text(encoding="utf-8").splitlines()
        start = next((i for i, ln in enumerate(lines) if _re.match(r"^## §Boot-Extension\s*$", ln)), None)
        if start is None:
            continue
        end = next((i for i in range(start + 1, len(lines))
                    if lines[i].startswith("## §") and bi._is_entry_section_heading(lines[i][3:])), len(lines))
        rows += [(entry.relative_to(root).as_posix(), i + 1, lines[i])
                 for i in range(start, end) if DROPPED_READ.search(lines[i])]
    pointers = sorted(p.relative_to(root).as_posix() for p in (Path(root) / "agents").glob("*/*-activation.md")
                      if not p.name.endswith("-compact-continue-activation.md"))
    for rel in list(ENTRY_ROUTES) + pointers:
        path = Path(root) / rel
        if path.is_file():
            rows += [(rel, i + 1, ln) for i, ln in enumerate(path.read_text(encoding="utf-8").splitlines())
                     if DROPPED_READ.search(ln)]
    return rows


def _body(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").split("\n---\n", 1)[1]


class ToolbeltRoutesEveryMoment(unittest.TestCase):
    """AC6 (amended, A208 evt 2069): the belt names every command the cut fast path and the digest tell
    an agent to run. A command is a backticked `python3 vault/tools/<tool>.py ...`; a conditional step
    (a clone's bring-up, a Tier-3 board) names its tool bare and is not counted.

    THE DATED EXEMPTION IS GONE (A209's ruling, evt 2132; deleted by the cutover commit, as it promised). Until
    the cutover the fast path was today's, whose Group 3 re-render step ran the crew-brief renderer `6510afc7`,
    which A208's ruled belt membership does not include; that one tool was exempt, in this class only, behind a
    staleness test. The cut fast path no longer runs it, so the check holds with NO exemption: every command
    either boot file tells an agent to run is on the belt, and the belt is one generated file that every
    agent's view carries. (Slice 1's review round and the cutover commit each defined this class; the second
    shadowed the first, so the exemption version never ran in the merged tree. One class remains.)"""

    @staticmethod
    def tools_named(body):
        return set(_re.findall(r"`[^`]*?python3 vault/tools/([A-Za-z0-9_.-]+)\.py[^`]*`", body))

    def named_and_belt(self):
        g = _generator()
        on_belt = {Path(e["_path"]).stem for e in g.collect_belt_entries(ROOT)}
        named = set()
        for rel in (".tropo/boot-fast-path.md", ".tropo/boot-digest.md"):
            named |= self.tools_named(_body(rel))
        return named, on_belt

    def test_every_command_the_fast_path_and_digest_run_is_on_the_belt(self):
        named, on_belt = self.named_and_belt()
        self.assertGreater(len(named), 8, named)
        self.assertEqual(set(), named - on_belt, "named by the boot, off the belt")

    def test_the_check_can_fail_for_a_tool_the_boot_runs_and_the_belt_lacks(self):
        """The mutation for the test above, now the exemption is gone: a boot file that tells the agent to run the
        crew-brief renderer (the tool the exemption was for) is reported, and so is a tool no belt entry names."""
        named, on_belt = self.named_and_belt()
        self.assertNotIn("6510afc7", on_belt, "the belt now carries 6510afc7: this scenario needs another tool")
        mutated = named | self.tools_named("then `python3 vault/tools/6510afc7.py` re-renders the brief")
        self.assertEqual({"6510afc7"}, mutated - on_belt)
        self.assertEqual({"tropo-not-on-any-belt"}, (named | {"tropo-not-on-any-belt"}) - on_belt)


class ReadContractOneCommit(unittest.TestCase):
    """AC9: the read contract is the three reads everywhere, and every route line that still names a
    dropped read carries a reviewed disposition."""

    def test_the_fast_path_declares_exactly_the_three_reads(self):
        declared = [_json.loads(m)["path"] for m in
                    _re.findall(r"<!-- tropo-boot-read (\{.*?\}) -->", _body(".tropo/boot-fast-path.md"))]
        self.assertEqual([".tropo/boot-fast-path.md", VIEW_PATH, ".tropo/boot-digest.md"], declared)

    def test_no_agent_marker_names_a_dropped_default(self):
        for entry in sorted((ROOT / "vault/agents").glob("*.md")):
            found = bi.extract_section(entry.read_text(encoding="utf-8"), ("boot-extension",))
            for m in _re.findall(r"<!-- tropo-boot-read (\{.*?\}) -->", found[1] if found else ""):
                with self.subTest(entry=entry.name):
                    self.assertNotRegex(_json.loads(m)["path"], DROPPED_READ)

    def test_the_canonical_rule_and_the_rerun_commands_name_the_view(self):
        from lib import orient_boot_current as obc
        canon = (ROOT / "vault/playbooks/99341618.md").read_text(encoding="utf-8")
        rule = next(ln for ln in canon.splitlines() if ln.startswith("**Established-agent path:**"))
        for needle in (".tropo/boot-fast-path.md", ".tropo/boot-digest.md", VIEW_PATH, "--view",
                       "recommend a response and ask whether to pursue it"):
            self.assertIn(needle, rule)
        self.assertTrue(obc.RERUN_COMMAND.endswith("--view"), obc.RERUN_COMMAND)
        self.assertIn("--view'),", (TOOLS / "lib/boot_reads.py").read_text(encoding="utf-8"))

    def test_every_route_line_naming_a_dropped_read_has_a_reviewed_disposition(self):
        fixture = _json.loads(DISPOSITIONS.read_text(encoding="utf-8"))
        self.assertEqual(DROPPED_READ.pattern, fixture["census"], "the fixture was built from another census")
        reviewed = {(r["path"], r["line_sha256"]): r["disposition"] for r in fixture["rows"]}
        self.assertTrue(set(reviewed.values()) <= {"rewritten", "kept", "retained"})
        undispositioned = ["{}:{}: {}".format(p, n, ln[:100]) for p, n, ln in route_census(ROOT)
                           if (p, hashlib.sha256(ln.encode()).hexdigest()[:16]) not in reviewed]
        self.assertEqual([], undispositioned)

    def test_the_boot_derivation_fingerprints_are_fresh(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("validate_for_boot_view", str(TOOLS / "tropo-validate.py"))
        validate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(validate)
        findings, checked, defects = validate.check_boot_derivation_fresh(ROOT)
        self.assertEqual(0, defects, findings)


class SoulDeliveredOnce(unittest.TestCase):
    """AC13: the fast path records the soul with --terse; the view is its only full delivery."""

    def test_the_fast_paths_soul_step_is_terse_and_no_plain_soul_call_remains(self):
        body = _body(".tropo/boot-fast-path.md")
        calls = _re.findall(r"tropo-boot-identity\.py soul[^`]*", body)
        self.assertEqual(1, len(calls), calls)
        self.assertIn("--terse", calls[0])


class MeasurementRetainedRoutes(unittest.TestCase):
    """The measured Codex route includes mandated reads outside the numbered bold list."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "measure_boot_view_routes", TOOLS / "tests/measure_boot_view_bytes_f01592f200c8.py")
        self.measurement = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.measurement)

    def test_non_claude_mandatory_read_counts_even_when_not_a_bold_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text(
                '0. **`STUDIO.md`** -- defaults\n'
                '**If your harness is not Claude Code, read `CLAUDE.md` in this folder before operating**,\n'
                'Read `CLAUDE.md` in this folder before operating.\n', encoding="utf-8")
            self.assertEqual(["CLAUDE.md", "STUDIO.md"], self.measurement.agents_md_reads(root))

    def test_a_reference_without_a_required_read_does_not_add_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text('See `CLAUDE.md` for history.\n', encoding="utf-8")
            self.assertEqual([], self.measurement.agents_md_reads(root))

    def test_a_missing_mandated_file_is_named_as_unmeasured(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text(
                '**If your harness is not Claude Code, read `CLAUDE.md` in this folder before operating**.\n',
                encoding="utf-8")
            missing = []
            for rel in self.measurement.agents_md_reads(root):
                self.measurement.size(root, rel, missing)
            self.assertEqual(["CLAUDE.md"], missing)


if __name__ == "__main__":
    unittest.main(verbosity=2)
