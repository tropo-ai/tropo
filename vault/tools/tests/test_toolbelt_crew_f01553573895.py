"""f01553573895: the toolbelt's crew directory. Membership comes from the unified agent entry, and each
row carries a session marker read by the lineage's own generation-aware reader.

THE RULING (Argus A209, 6 October 2026, the task's What to Do), as this file checks it:

1. An agent is on the directory when its unified entry (`vault/agents/*.md`, `type: agent`) has a real
   `party_uid` (present, not null, not empty), its `state` is not `archived`, and its lineage holds at
   least one birth. `status` is not read: `tropo-lineage.py retire` writes `status: retired` into the
   entry at every session's close, which is what made the first fix (`ce5f6df7b`) drop the agent.
2. The session column is `live` while the latest generation is not retired and
   `between sessions (<generation> retired <date>)` once it is, decided by `tropo-lineage.py current()`,
   never by the file's last line.
3. `state: archived` (with `status: RETIRED`) withdraws an agent: its row is gone.
4. The rows stay sorted by slug, then role, then party.

THE WALK USES THE REAL WRITERS AND THE REAL READER. Every lineage line and every lifecycle field in the
scratch Studios below is written by the real `tropo-lineage.py born` and `retire`; the reader is the
generator's own `collect_crew` rendered by its own `emit_belt_card`, the two calls its `main()` composes,
and the table is parsed back the way a reader parses it. The mutation controls that prove each of these
tests can fail are `mutate_toolbelt_crew_f01553573895.py`.

Run from vault/tools:
    env -u PYTHONPATH python3 -B -m unittest tests.test_toolbelt_crew_f01553573895 -v
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from .git_env import child_env_keeping_telemetry
except ImportError:
    from git_env import child_env_keeping_telemetry

LINEAGE = TOOLS / "tropo-lineage.py"
GENERATOR = TOOLS / "tropo-generate-capability-catalogs.py"
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def load_generator():
    spec = importlib.util.spec_from_file_location("catalogs_for_f01553573895", str(GENERATOR))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def crew_rows(card: str) -> list:
    """The Crew table of a rendered toolbelt as a reader parses it: (agent, role, party uid, session) in
    printed order. The header, the separator and the empty-table line are not rows; a table without a
    fourth column reads its session as None."""
    section = card.split("\n## Crew\n", 1)[1].split("\n---\n", 1)[0]
    rows = []
    for line in section.splitlines():
        if not line.startswith("|") or line.startswith("| Agent |") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0].startswith("("):
            continue
        rows.append((cells[0], cells[1], cells[2].strip("`"), cells[3] if len(cells) > 3 else None))
    return rows


class ScratchStudio:
    """A Studio in a temp directory holding genesis-shaped agents: an activation pointer carrying
    `agent_uid:` (what `tropo-lineage.py resolve_entry` follows) and the unified entry it points at."""

    def __init__(self, case: unittest.TestCase, generator):
        self.case, self.g = case, generator
        self.root = Path(tempfile.mkdtemp(prefix="crew-f01553573895-"))
        case.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "vault" / "agents").mkdir(parents=True)
        self.env = child_env_keeping_telemetry(strip=("GIT_", "TROPO_"), drop=("CLAUDE_ENV_FILE",))

    def agent(self, slug, uid, party="bbbb0001", role="Builder", kind="agent", pointer=True):
        """`party` None writes no party_uid line at all; any other value is written as given."""
        if pointer:
            (self.root / "agents" / slug).mkdir(parents=True, exist_ok=True)
            (self.root / "agents" / slug / f"{slug}-activation.md").write_text(
                f"---\nuid: ffff{uid[4:]}\ntype: agent-configurator\nagent: {slug}\nagent_uid: {uid}\n---\n\n"
                f"# {slug} activation\n", encoding="utf-8")
        head = [f"uid: {uid}", f"type: {kind}", f"agent: {slug}", f"role: {role}"]
        if party is not None:
            head.append(f"party_uid: {party}")
        head += ["status: active", "state: active"]
        self.entry(uid).write_text("---\n" + "\n".join(head) + "\n---\n\n# " + slug + "\n", encoding="utf-8")
        return uid

    def entry(self, uid) -> Path:
        return self.root / "vault" / "agents" / f"{uid}.md"

    def field(self, uid, name):
        m = re.search(rf"^{name}:[ \t]*(.*)$", self.entry(uid).read_text(encoding="utf-8"), re.M)
        return m.group(1).strip().strip("'\"") if m else None

    def set_fields(self, uid, **fields):
        """Edit this scratch entry's frontmatter lines in place (a scratch file, never a real entry)."""
        text = self.entry(uid).read_text(encoding="utf-8")
        for name, value in fields.items():
            text, n = re.subn(rf"^{name}:.*$", f"{name}: {value}", text, count=1, flags=re.M)
            self.case.assertEqual(1, n, f"the scratch entry has no {name}: line to set")
        self.entry(uid).write_text(text, encoding="utf-8")

    def lineage(self, *args) -> dict:
        p = subprocess.run([sys.executable, "-B", str(LINEAGE), "--root", str(self.root), *args],
                           capture_output=True, text=True, timeout=180, env=self.env)
        self.case.assertEqual(0, p.returncode, f"tropo-lineage.py {' '.join(args)} refused:\n{p.stderr[-1500:]}")
        try:
            return json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {}

    def born(self, slug) -> str:
        return self.lineage("born", "--agent", slug, "--by", "f01553573895-test", "--no-commit")["generation"]

    def retire(self, slug, gen):
        letter = self.root / f"letter-{slug}-{gen}.md"
        letter.write_text(f"{slug} {gen}: the letter for the next generation.\n", encoding="utf-8")
        self.lineage("retire", "--agent", slug, "--generation", gen, "--letter", str(letter), "--no-commit")

    def records(self, slug) -> list:
        path = self.root / "agents" / slug / "lineage.jsonl"
        return [json.loads(ln) for ln in path.read_text(encoding="utf-8").split("\n") if ln.strip()]

    def retired_on(self, slug, gen) -> str:
        """The date on `gen`'s own retirement row, read from the file here (the test's own oracle)."""
        dates = [r["at"][:10] for r in self.records(slug) if r.get("t") == "retired" and r.get("gen") == gen]
        self.case.assertEqual(1, len(dates), f"{slug} {gen} should have exactly one retirement row")
        return dates[0]

    def card(self) -> str:
        return self.g.emit_belt_card([], "2026-01-01", self.g.collect_crew(self.root))

    def rows(self) -> list:
        return crew_rows(self.card())


class _Case(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.g = load_generator()

    def setUp(self):
        self.s = ScratchStudio(self, self.g)


class CrewWalk(_Case):
    """Born, retire, born again, archive: each step through the real writer, then the generator."""

    def test_a_birth_lists_the_agent_live(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.assertEqual("G1", self.s.born("ada"))
        self.assertEqual([("ada", "Builder", "bbbb0001", "live")], self.s.rows())

    def test_a_retired_session_stays_listed_between_sessions_with_its_generation_and_date(self):
        uid = self.s.agent("ada", "aaaa0001", party="bbbb0001")
        gen = self.s.born("ada")
        self.s.retire("ada", gen)
        # The premise the first fix missed: the real retirement writer projects status: retired.
        self.assertEqual("retired", self.s.field(uid, "status"))
        when = self.s.retired_on("ada", gen)
        self.assertRegex(when, DATE)
        self.assertEqual([("ada", "Builder", "bbbb0001", f"between sessions ({gen} retired {when})")],
                         self.s.rows())

    def test_the_next_birth_is_live_with_the_new_generation(self):
        uid = self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.s.retire("ada", self.s.born("ada"))
        self.assertEqual("G2", self.s.born("ada"))
        self.assertEqual(("active", "G2"), (self.s.field(uid, "status"), self.s.field(uid, "generation")))
        self.assertEqual([("ada", "Builder", "bbbb0001", "live")], self.s.rows())
        # And the next close names the new generation, not the old one.
        self.s.retire("ada", "G2")
        self.assertEqual([("ada", "Builder", "bbbb0001", f"between sessions (G2 retired {self.s.retired_on('ada', 'G2')})")],
                         self.s.rows())

    def test_an_archived_entry_leaves_the_directory(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        withdrawn = self.s.agent("bea", "aaaa0002", party="bbbb0002", role="Reader")
        self.s.born("ada")
        self.s.retire("bea", self.s.born("bea"))
        self.assertEqual(["ada", "bea"], [r[0] for r in self.s.rows()], "both listed before the archive")
        self.s.set_fields(withdrawn, state="archived", status="RETIRED")
        self.assertEqual([("ada", "Builder", "bbbb0001", "live")], self.s.rows())

    def test_an_entry_with_a_null_party_is_not_listed(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        spellings = {"cyd": "null", "dan": "~", "eli": "''", "fay": "NULL", "gil": '"null"', "hal": None}
        for n, (slug, party) in enumerate(sorted(spellings.items()), start=2):
            self.s.agent(slug, f"aaaa000{n}", party=party)
        for slug in ["ada", *spellings]:
            self.s.born(slug)
        self.assertEqual([("ada", "Builder", "bbbb0001", "live")], self.s.rows())

    def test_an_entry_with_no_lineage_is_not_listed(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.s.agent("dov", "aaaa0002", party="bbbb0002")
        self.s.born("ada")
        self.assertFalse((self.s.root / "agents" / "dov" / "lineage.jsonl").exists())
        self.assertEqual([("ada", "Builder", "bbbb0001", "live")], self.s.rows())

    def test_an_entry_of_another_type_is_not_listed(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.s.agent("ivo", "aaaa0002", party="bbbb0002", kind="agent-configurator")
        self.s.born("ada")
        self.s.born("ivo")
        self.assertEqual(["ada"], [r[0] for r in self.s.rows()])

    def test_an_unreadable_lineage_is_not_listed_and_the_generator_says_so(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.s.agent("jon", "aaaa0002", party="bbbb0002")
        self.s.born("ada")
        self.s.born("jon")
        with open(self.s.root / "agents" / "jon" / "lineage.jsonl", "a", encoding="utf-8") as fh:
            fh.write('{"t": "ret')
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            rows = self.s.rows()
        self.assertEqual(["ada"], [r[0] for r in rows])
        self.assertIn("jon", said.getvalue())
        self.assertIn("not in the crew directory", said.getvalue())

    def test_rows_sort_by_slug_then_role_then_party_not_by_file_order(self):
        """The entry files sort 0a, 1a, 2a, 3a, 4a: ada, zoe, ada, mia, ada. The rows must not."""
        self.s.agent("zoe", "1a000001", party="cccc0001", role="Reader")
        self.s.agent("ada", "2a000002", party="cccc0002", role="Builder")
        self.s.agent("mia", "3a000003", party="cccc0003", role="Keeper")
        self.s.agent("ada", "0a000004", party="cccc0000", role="Builder", pointer=False)
        self.s.agent("ada", "4a000005", party="cccc0009", role="Archivist", pointer=False)
        for slug in ("zoe", "ada"):
            self.s.born(slug)
        self.s.retire("mia", self.s.born("mia"))
        self.assertEqual([("ada", "Archivist", "cccc0009"), ("ada", "Builder", "cccc0000"),
                          ("ada", "Builder", "cccc0002"), ("mia", "Keeper", "cccc0003"),
                          ("zoe", "Reader", "cccc0001")],
                         [r[:3] for r in self.s.rows()])

    def test_the_table_keeps_its_three_columns_and_adds_one_session_column(self):
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.s.born("ada")
        card = self.s.card()
        self.assertIn("\n| Agent | Role | Party UID | Session |\n|---|---|---|---|\n", card)
        self.assertIn("\n| ada | Builder | `bbbb0001` | live |\n", card)

    def test_an_empty_directory_still_prints_a_four_cell_line(self):
        card = self.g.emit_belt_card([], "2026-01-01", [])
        self.assertEqual([], crew_rows(card))
        empty = [ln for ln in card.split("\n## Crew\n", 1)[1].splitlines() if ln.startswith("| (")]
        self.assertEqual(1, len(empty), card)
        self.assertEqual(5, empty[0].count("|"))


class LateWrittenPredecessorRetirement(_Case):
    """The order a concurrent session produces: G2 is born while G1 is still open, and G1's retirement is
    written afterwards. The latest generation is G2 and it is running; the file's last line says retired."""

    def test_a_predecessor_retirement_written_after_the_successor_birth_leaves_the_agent_live(self):
        uid = self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.assertEqual("G1", self.s.born("ada"))
        self.assertEqual("G2", self.s.born("ada"))
        self.s.retire("ada", "G1")
        last = self.s.records("ada")[-1]
        self.assertEqual(("retired", "G1"), (last.get("t"), last.get("gen")), "the premise: the last line closes G1")
        self.assertEqual(("active", "G2"), (self.s.field(uid, "status"), self.s.field(uid, "generation")))
        self.assertEqual([("ada", "Builder", "bbbb0001", "live")], self.s.rows())


class TheDateIsTheCurrentGenerationsOwnFirstRetirement(_Case):
    """T108's first-hand pass: two ways the date in `between sessions (<gen> retired <date>)` could come from the wrong row
    survived the builder's five mutants, because the real tool stamps every row with today and a wrong row reads the same.
    Every row here gets its own day, so a date taken from the wrong row differs."""

    def redate(self, slug) -> list:
        path = self.s.root / "agents" / slug / "lineage.jsonl"
        rows = self.s.records(slug)
        for position, row in enumerate(rows, 1):
            row["at"] = f"2026-{position:02d}-15T00:00:00Z"
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        return rows

    def test_a_late_predecessor_retirement_does_not_lend_its_date_to_the_successor(self):
        """G2 is born while G1 is open, G1's retirement is written afterwards, and G2 closes later still: the marker names
        G2's own close, not the first retirement row after G2's birth (which is G1's)."""
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        self.s.born("ada")
        self.s.born("ada")
        self.s.retire("ada", "G1")
        self.s.retire("ada", "G2")
        rows = self.redate("ada")
        own = [r for r in rows if r.get("t") == "retired" and r.get("gen") == "G2"]
        late = [r for r in rows if r.get("t") == "retired" and r.get("gen") == "G1"]
        self.assertEqual((1, 1), (len(own), len(late)), "premise: one retirement row for each generation")
        self.assertNotEqual(own[0]["at"][:10], late[0]["at"][:10], "premise: the two retirements carry different days")
        self.assertEqual([("ada", "Builder", "bbbb0001", f"between sessions (G2 retired {own[0]['at'][:10]})")],
                         self.s.rows())

    def test_two_retirement_rows_for_one_generation_show_the_first(self):
        """A generation's retirement written twice (a hand repair, a re-run): the first row is the one `current()` counted
        and the one the marker names."""
        self.s.agent("ada", "aaaa0001", party="bbbb0001")
        gen = self.s.born("ada")
        self.s.retire("ada", gen)
        rows = self.redate("ada")
        first = rows[-1]["at"][:10]
        again = dict(rows[-1], at="2026-12-15T00:00:00Z")
        with open(self.s.root / "agents" / "ada" / "lineage.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(again) + "\n")
        self.assertNotEqual(first, again["at"][:10], "premise: the repeat carries a different day")
        self.assertEqual([("ada", "Builder", "bbbb0001", f"between sessions ({gen} retired {first})")], self.s.rows())


class RealStudio(unittest.TestCase):
    """This Studio's own entries. Not a roster typed into the test: the oracle is each entry's frontmatter,
    read here with a regex of its own, so a missing agent is caught whoever is mid-session today."""

    def test_every_entry_with_a_party_uid_and_not_archived_is_in_the_generated_table(self):
        files = sorted((ROOT / "vault" / "agents").glob("*.md"))
        if not files:
            self.skipTest("this Studio has no unified agent entries")
        want = {}
        for entry in files:
            head = entry.read_text(encoding="utf-8").split("\n---", 1)[0]
            f = dict(re.findall(r"^(type|agent|party_uid|state):[ \t]*['\"]?([^'\"\s#]*)", head, re.M))
            if f.get("type", "").lower() != "agent" or f.get("state", "").lower() == "archived":
                continue
            if f.get("party_uid", "").lower() in ("", "null", "~", "none"):
                continue
            want[f["agent"]] = f["party_uid"]
        self.assertTrue(want, "the oracle found no entry with a party uid: it read nothing")
        g = load_generator()
        entries = g.collect_belt_entries(ROOT)
        rows = crew_rows(g.emit_belt_card(entries, g.belt_date(ROOT, entries), g.collect_crew(ROOT)))
        listed = {row[0]: row for row in rows}
        missing = sorted(set(want) - set(listed))
        self.assertEqual([], missing, "entries with a party uid, not archived, absent from the crew table")
        for slug, party in want.items():
            self.assertEqual(party, listed[slug][2], slug)
            self.assertRegex(listed[slug][3] or "", r"^(live|between sessions \(\S+ retired \d{4}-\d{2}-\d{2}\))$",
                             slug)


if __name__ == "__main__":
    unittest.main()
