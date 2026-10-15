"""f01592f200c8 AC16: the toolbelt carries the routes a cold reader needs, each written once in the
owning tool's own frontmatter.

THE DEFECT. A Haiku cold reader given only the toolbelt and the boot view (sa.cold-boot record 250,
ruled PARTIAL by Metis G155) found seven routes missing or cut off: the shipping procedure
(RELEASING.md) from "Close and release"; the task-mint invocation, cut by `_belt_trigger` at 150
characters; `--include-archive`; the emit's `--work` link; "same generation, never born"; the type's
capsule and the amendment tool for a locked spec; the fallback when there is no Claude observer.

THE CURE. A one-line `belt_hint:` in the owning tool's frontmatter, rendered in full after the tool's
trigger by `emit_belt_card`; `belt_invocation:` for the two routes that are an invocation. No second
hand-kept catalog; the 32 entries and the 10,000-character cap stand.

WHAT THESE TESTS READ. The hint renderer on synthetic entries (what it must and must not do), then the
REAL tree: the generator's own `collect_belt_entries` and `emit_belt_card` over the tools in this
checkout, and the committed `.tropo/toolbelt.md` that agents actually read. The controls that prove each
can fail are `mutate_toolbelt_routes_f01592f200c8.py`.

Run from vault/tools:
    env -u PYTHONPATH python3 -B -m unittest tests.test_toolbelt_routes_f01592f200c8 -v
"""
from __future__ import annotations

import copy
import importlib.util
import re
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
GENERATOR = TOOLS / "tropo-generate-capability-catalogs.py"

#: The reader's sealed questions that failed, as (question, tool script, text its belt line must carry).
#: The text is what a reader needs to act: a flag, a file or a sibling tool. Each is checked on the
#: owning tool's OWN line, so a route that moved to a neighbour's line does not pass.
ROUTES = (
    ("Q1 same generation, never born", "tropo-compact-continue.py", ("never `born`",)),
    ("Q2 archived records", "tropo-vault-search.py", ("--include-archive",)),
    ("Q3 task-mint invocation", "tropo-scope.py", ("--new task", "--title", "--author")),
    # Two mechanisms carry this one fact (the invocation shows the flag, the hint says what it is), so each
    # needle is one only that mechanism supplies: removing either alone turns the test red.
    ("Q4 the emit's work link", "tropo-emit-event.py", ("--work <uid>", "the record the event is about")),
    ("Q6 shipping procedure", "tropo-roadmap.py", ("RELEASING.md",)),
    ("Q8 capsule and amendment route", "tropo-check-one.py",
     ("tropo-<type>.capsule.md", "tropo-bounded-amend.py")),
    ("Q9 no Claude observer", "tropo-boot-read-report.py", ("--harness codex", "unobservable")),
)

LINE = re.compile(r"^- `python3 vault/tools/(tropo-[a-z0-9-]+\.py)")


def load_generator():
    spec = importlib.util.spec_from_file_location("catalogs_for_f01592f200c8", str(GENERATOR))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def belt_lines(card: str) -> dict:
    """The belt's tool lines keyed by script name, as a reader finds them. A name that appears on two
    lines is a defect of the card, so the first is kept and the count is asserted separately."""
    lines = {}
    for line in card.splitlines():
        m = LINE.match(line)
        if m and m.group(1) not in lines:
            lines[m.group(1)] = line
    return lines


def entry(**fields) -> dict:
    base = {"_path": "vault/tools/tropo-x.py", "_kind": "tool", "belt_moment": "find and read",
            "belt_invocation": "python3 vault/tools/tropo-x.py", "trigger_description": "Reach for x. A second sentence."}
    base.update(fields)
    return base


class HintRendering(unittest.TestCase):
    """What the renderer does with a `belt_hint`, on synthetic entries."""

    @classmethod
    def setUpClass(cls):
        cls.gen = load_generator()

    def render(self, **fields) -> str:
        card = self.gen.emit_belt_card([entry(**fields)], "2026-01-01", [])
        return belt_lines(card)["tropo-x.py"]

    def test_the_hint_follows_the_trigger_on_the_same_line(self):
        self.assertEqual(self.render(belt_hint="Route: file.md."),
                         "- `python3 vault/tools/tropo-x.py` — Reach for x. Route: file.md.")

    def test_no_hint_renders_exactly_as_before(self):
        """An entry without a hint must not change by a space: 32 lines depend on it."""
        self.assertEqual(self.render(), "- `python3 vault/tools/tropo-x.py` — Reach for x.")

    def test_an_empty_hint_is_no_hint(self):
        self.assertEqual(self.render(belt_hint="   "), self.render())

    def test_a_long_hint_is_never_cut(self):
        """The trigger is cut at 150 characters, which is what lost the mint invocation; a hint exists
        to carry what that cut loses, so it is not cut by the same rule."""
        hint = "Route " + "x" * 400 + " end."
        self.assertTrue(self.render(belt_hint=hint).endswith(hint))

    def test_a_hint_with_no_trigger_follows_the_dash_alone(self):
        self.assertEqual(self.render(trigger_description="", domain="", description="", belt_hint="Only a hint."),
                         "- `python3 vault/tools/tropo-x.py` — Only a hint.")

    def test_whitespace_in_a_hint_is_collapsed(self):
        self.assertIn(" a b c.", self.render(belt_hint="a   b\tc."))


class RealRoutes(unittest.TestCase):
    """Each failed route is on the owning tool's line, in the belt this checkout generates and in the
    committed belt agents read."""

    @classmethod
    def setUpClass(cls):
        cls.gen = load_generator()
        cls.entries = cls.gen.collect_belt_entries(ROOT)
        cls.card = cls.gen.emit_belt_card(cls.entries, "2026-01-01", [])
        cls.lines = belt_lines(cls.card)
        committed = ROOT / ".tropo" / "toolbelt.md"
        cls.committed = belt_lines(committed.read_text(encoding="utf-8")) if committed.is_file() else {}

    def test_every_failed_route_is_on_its_tools_line(self):
        for question, tool, needles in ROUTES:
            with self.subTest(question):
                self.assertIn(tool, self.lines, f"{tool} is not on the belt")
                for needle in needles:
                    self.assertIn(needle, self.lines[tool], f"{question}: {needle!r} is not on {tool}'s line")

    def test_the_committed_belt_carries_them_too(self):
        """The file agents read, not only what the generator would write. It fails until the belt is
        regenerated after a hint changes."""
        self.assertTrue(self.committed, ".tropo/toolbelt.md is missing or has no tool lines")
        for question, tool, needles in ROUTES:
            with self.subTest(question):
                self.assertIn(tool, self.committed, f"{tool} is not on the committed belt")
                for needle in needles:
                    self.assertIn(needle, self.committed[tool],
                                  f"{question}: {needle!r} is not on {tool}'s committed line")

    def test_every_route_names_something_that_exists(self):
        """A route to a file that is not there is the original defect (a belt that advertises what the
        Studio lacks). These are the three files the hints name."""
        self.assertTrue((ROOT / "RELEASING.md").is_file(), "RELEASING.md is not at the Studio root")
        self.assertTrue((TOOLS / "tropo-bounded-amend.py").is_file(), "tropo-bounded-amend.py is missing")
        self.assertTrue((ROOT / "vault" / "capsules" / "tropo-task.capsule.md").is_file(),
                        "the capsule pattern the hint names has no example here")

    def test_the_caps_stand(self):
        self.assertLessEqual(len(self.entries), self.gen.BELT_MAX_ENTRIES)
        self.assertLessEqual(len(self.card), self.gen.BELT_BUDGET_CHARS,
                             f"the belt is {len(self.card)} characters; shorten a hint, do not raise the cap")

    def test_no_line_ends_in_a_dangling_comma(self):
        """A folded two-line `trigger_description:` is read by the generator's line-based extractor as
        its first line only, so the belt printed 'before the greeting,.' for the read report. The cure
        is the tool's own frontmatter (one line, the same YAML value); this is the reader that notices."""
        for tool, line in self.lines.items():
            with self.subTest(tool):
                self.assertNotRegex(line, r",\.?\s*$", f"{tool}'s belt line ends mid-clause: {line[-60:]!r}")
                self.assertNotIn(",.", line, f"{tool}'s belt line has ',.' where its trigger was cut at a comma")

    def test_no_tool_is_listed_twice(self):
        names = [m.group(1) for m in (LINE.match(l) for l in self.card.splitlines()) if m]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names), len(self.entries), "a belt entry rendered no line")


class Control(unittest.TestCase):
    """Remove a tool's own hint or invocation and exactly its route disappears, and no other."""

    @classmethod
    def setUpClass(cls):
        cls.gen = load_generator()
        cls.entries = cls.gen.collect_belt_entries(ROOT)

    def without(self, tool: str, *keys: str) -> dict:
        entries = copy.deepcopy(self.entries)
        for e in entries:
            if Path(e["_path"]).name == tool:
                for key in keys:
                    self.assertIn(key, e, f"{tool} has no {key} to remove: the control would change nothing")
                    del e[key]
        return belt_lines(self.gen.emit_belt_card(entries, "2026-01-01", []))

    def test_removing_the_release_hint_removes_the_shipping_route_only(self):
        lines = self.without("tropo-roadmap.py", "belt_hint")
        self.assertNotIn("RELEASING.md", lines["tropo-roadmap.py"])
        for question, tool, needles in ROUTES:
            if tool != "tropo-roadmap.py":
                for needle in needles:
                    self.assertIn(needle, lines[tool], f"{question} lost {needle!r} when an unrelated hint went")

    def test_removing_the_scope_invocation_loses_the_mint_route(self):
        lines = self.without("tropo-scope.py", "belt_invocation")
        self.assertNotIn("--new task", lines["tropo-scope.py"])


if __name__ == "__main__":
    unittest.main()
