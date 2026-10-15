#!/usr/bin/env python3
"""C7 f0151ea6799c: the fold rule's readers state it, the pin cap counts every pin, the bounds have one home.

Paired test-spec f015477b1cf9. Controls: tests/mutate_c7_fold_readers_f0151ea6799c.py.

Every structural test asserts its named NEGATIVE first (the old sentence is absent from live
text), then the new framing, so a new sentence added beside an old one cannot pass (test-spec,
"What else could produce the same verdict"). "Live text" excludes a dated superseded note:
an italic parenthetical `*( ... )*` that carries an ISO date, or a frontmatter `*_note` field.

Run from vault/tools:  python3 -m unittest tests.test_c7_fold_readers_f0151ea6799c -v
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import operator
import re
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
sys.path.insert(0, str(TOOLS))
from lib import memory_surfaces  # noqa: E402

FAST_PATH = ROOT / ".tropo" / "boot-fast-path.md"
LOOP = ROOT / "vault" / "files" / "4a895e0f.md"
CURATOR = ROOT / "agents" / "sa" / "sa.memory-curator" / "sa.memory-curator.md"
SKILL = ROOT / "vault" / "skills" / "tropo-memory-write.md"
ENTRIES = ROOT / "vault" / "agents"
CAPSULE = ROOT / "vault" / "capsules" / "tropo-memory.capsule.md"
VALIDATE = TOOLS / "tropo-validate.py"
FRESHNESS = TOOLS / "tropo-check-memory-freshness.py"

#: An italic parenthetical that carries an ISO date: the convention these surfaces use for
#: history kept in place ("*(Corrected 2026-09-08 by ...)*"). A note is one paragraph: it may
#: wrap lines but never crosses a blank line. Without that bound, an unclosed "*(" joined to
#: the next dated note and everything between was stripped as history, a live stale line
#: included (sa.skeptic 212, finding 2; the fixture in test_an_unclosed_parenthetical_...).
_IN_NOTE = r"(?:(?!\)\*|\n[ \t]*\n).)"
DATED_NOTE = re.compile(r"\*\(" + _IN_NOTE + r"*?\d{4}-\d{2}-\d{2}" + _IN_NOTE + r"*?\)\*", re.S)

_validate = None


def validate():
    """tropo-validate loaded once, lazily: only the counter and the gate tests need it."""
    global _validate
    if _validate is None:
        spec = importlib.util.spec_from_file_location("tropo_validate_c7", VALIDATE)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _validate = module
    return _validate


def split(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{path} has no frontmatter"
    end = text.index("\n---", 4)
    return yaml.safe_load(text[4:end]) or {}, text[end + 4:]


def live(text: str) -> str:
    """The text with every dated superseded note removed."""
    return DATED_NOTE.sub(" ", text)


def live_frontmatter(fm: dict) -> str:
    """Every frontmatter value except the *_note history fields."""
    return "\n".join(str(v) for k, v in fm.items() if not str(k).endswith("_note"))


# ── AC1 ──────────────────────────────────────────────────────────────────────────────────
class FastPath(unittest.TestCase):
    """AC1: the agent's own fold after close, with the sweep as backstop, is stated where the boot reads it.

    RE-POINTED by f01592f200c8's cutover (step 5), not loosened. The cut fast path has no numbered Group 2
    step 4: its statement is the fast path's one memory line (nothing curated at boot, the log never read at
    boot, each agent folds its own surface after its close), and the sweep as backstop is the canonical
    playbook's, which the cut fast path points to. Every fact this class asserted before is still asserted,
    each where it now lives, and the old mechanism sentence is now refused in BOTH places and in the whole of
    each, not only in one line."""

    PLAYBOOK = ROOT / "vault" / "playbooks" / "99341618.md"

    def memory_line(self) -> str:
        lines = [ln for ln in FAST_PATH.read_text(encoding="utf-8").splitlines()
                 if ln.startswith("No memory is curated at boot")]
        self.assertEqual(len(lines), 1, "the fast path must carry exactly one memory line")
        return lines[0]

    def canon_curation_paragraph(self) -> str:
        paragraphs = [p for p in self.PLAYBOOK.read_text(encoding="utf-8").split("\n\n")
                      if p.startswith("**Memory curation is not the booting agent's job")]
        self.assertEqual(len(paragraphs), 1, "the canonical playbook must carry exactly one curation paragraph")
        return paragraphs[0]

    def test_old_mechanism_sentence_absent(self):
        old = "curation is the weekly fleet-ops sweep"
        self.assertNotIn(old, FAST_PATH.read_text(encoding="utf-8").lower())
        self.assertNotIn(old, self.PLAYBOOK.read_text(encoding="utf-8").lower())

    def test_fold_after_close_stated(self):
        line = self.memory_line()
        self.assertNotIn("curation is the weekly fleet-ops sweep", line.lower())
        self.assertIn("each agent folds its own surface after its close", line)
        self.assertIn("No memory is curated at boot", line)
        self.assertIn("never read at boot", line)
        paragraph = self.canon_curation_paragraph()
        self.assertIn("each agent folds its own surface as the step after its retirement broadcast", paragraph)
        self.assertIn("backstop", paragraph)

    def test_derivations_fresh(self):
        findings, checked, drifted = validate().check_boot_derivation_fresh(ROOT)
        self.assertGreaterEqual(checked, 1, "the gate found no boot derivation to check")
        self.assertEqual(drifted, 0, "\n".join(findings))


# ── AC2 ──────────────────────────────────────────────────────────────────────────────────
OLD_CRITERION = "No agent's memory-fold decision was made during that agent's own retirement"
OLD_CLAIM = "This loop is the only place F5 actually spawns `sa.memory-curator`, on both the boot side and the retirement side."
#: sha256 of v1_0_0_note's value at 9bac4ce7e, before C7. The note records the 2026-08-29
#: ruling that was correct then, and C7 must never rewrite it.
V1_0_0_NOTE_SHA256 = "08232830c6a90e0811ab8a013c7f419a26037f26c12b3adce4426c6eb28b83da"


class LoopEntry(unittest.TestCase):
    """AC2: loop 4a895e0f reads as the backstop; the two v1.0.0 sentences live only in v1_1_0_note."""

    def test_old_exit_criterion_not_live(self):
        fm, _ = split(LOOP)
        criteria = fm["goal"]["exit_criteria"]
        self.assertFalse([c for c in criteria if OLD_CRITERION.lower() in str(c).lower()],
                         "the superseded exit criterion is back in the live list")
        self.assertIn(OLD_CRITERION, fm["v1_1_0_note"])

    def test_only_place_claim_not_live(self):
        fm, body = split(LOOP)
        self.assertNotIn("the only place f5 actually spawns", live(body).lower())
        self.assertNotIn("the only place f5 actually spawns", live_frontmatter(fm).lower())
        self.assertIn(OLD_CLAIM, fm["v1_1_0_note"])

    def test_reads_as_the_backstop(self):
        fm, body = split(LOOP)
        self.assertIn("backstop", fm["goal"]["description"].lower())
        self.assertIn("## Since 2026-09-26: the backstop", body)
        self.assertIn("folds its own memory surface as the step after its retirement broadcast", body)

    def test_v1_0_0_note_unchanged(self):
        fm, _ = split(LOOP)
        self.assertEqual(hashlib.sha256(fm["v1_0_0_note"].encode("utf-8")).hexdigest(),
                         V1_0_0_NOTE_SHA256)


# ── AC3 ──────────────────────────────────────────────────────────────────────────────────
CURATOR_OLD_WORLD = (
    "the normal dispatch mode",
    "this is how memory curation happens now, full stop",
    "a retiring agent now only appends raw session memories; it never spawns this agent",
    "the normal mode, v2.0",
)


class CuratorClass(unittest.TestCase):
    """AC3: the curator names the agent's own fold as primary and the sweep as the backstop."""

    def live_text(self) -> str:
        fm, body = split(CURATOR)
        return (live_frontmatter(fm) + "\n" + live(body)).lower()

    def test_old_world_sentences_not_live(self):
        text = self.live_text()
        self.assertEqual([s for s in CURATOR_OLD_WORLD if s in text], [])

    def test_weekly_sweep_is_backstop(self):
        text = self.live_text()
        self.assertNotIn("the normal mode", text)
        self.assertNotIn("the normal dispatch mode", text)
        _, body = split(CURATOR)
        sweep = [ln for ln in body.splitlines() if ln.startswith("- **`trigger: weekly-sweep`**")]
        self.assertEqual(len(sweep), 1)
        self.assertIn("backstop", sweep[0])
        self.assertIn("## Weekly-Sweep Target Resolution (trigger: weekly-sweep — the backstop)", body)

    def test_primary_path_is_the_agents_own_fold(self):
        _, body = split(CURATOR)
        self.assertIn("## The primary path: each agent folds its own surface", body)
        self.assertIn("folds its own memory surface as the step after its retirement broadcast", body)

    def test_concision_rules_carried(self):
        _, body = split(CURATOR)
        section = body.split("## The primary path", 1)[1].split("\n## ", 1)[0]
        self.assertIn("at most 280 characters", section)          # rule 1
        self.assertIn("at most one why-clause", section)          # rule 1
        self.assertIn("A reinforcement is a count, not a paragraph", section)  # rule 3
        self.assertIn("Top-of-Mind holds at most 12 pins", section)            # rule 6
        self.assertIn("15 is the hard cap", section)                           # rule 6, under the cap

    def test_superseded_sentences_kept_as_history(self):
        fm, _ = split(CURATOR)
        note = fm["v2_1_note"]
        self.assertIn("2026-09-28", note)
        for phrase in ("the normal dispatch mode", "full stop", "it never spawns this agent",
                       "the normal mode, v2.0"):
            self.assertIn(phrase, note)


# ── AC4 ──────────────────────────────────────────────────────────────────────────────────
STALE_FAMILY = (
    re.compile(r"curation is the weekly fleet-ops sweep", re.I),
    re.compile(r"curator folds.{0,40}?retirement", re.I | re.S),
    re.compile(r"F5 boot-staleness gate inline", re.I),
    re.compile(r"catch-up curator fold", re.I),
)


def stale_framing_hits(root: Path) -> list[str]:
    """Every live match of the stale family in every unified entry (never a fixed list)."""
    hits = []
    for path in sorted((root / "vault" / "agents").glob("*.md")):
        text = live(path.read_text(encoding="utf-8"))
        for pattern in STALE_FAMILY:
            for m in pattern.finditer(text):
                hits.append(f"{path.name}: {m.group(0)!r}")
    return hits


class SkillAndSweep(unittest.TestCase):
    """AC4: the skill births one-line pins; no unified entry states the old mechanism as current."""

    def test_skill_step_5b_births_one_line_pins(self):
        text = SKILL.read_text(encoding="utf-8")
        step = text.split("\n5b. ", 1)[1].split("\n6. ", 1)[0]
        self.assertIn("A pin is born as one line of at most 280 characters", step)

    def test_no_stale_framing_in_entries(self):
        self.assertEqual(stale_framing_hits(ROOT), [])

    def test_the_sweep_reads_every_entry(self):
        """A planted stale line in a NEW entry is caught without editing the test."""
        with tempfile.TemporaryDirectory() as tmp:
            entries = Path(tmp) / "vault" / "agents"
            entries.mkdir(parents=True)
            (entries / "0000beef.md").write_text(
                "---\nuid: 0000beef\n---\nAppend there; the curator folds at retirement.\n"
                "*(Kept as history 2026-09-28: the curator folds at retirement.)*\n",
                encoding="utf-8")
            hits = stale_framing_hits(Path(tmp))
        self.assertEqual(len(hits), 1, hits)   # the live line only; the dated note is history

    def test_an_unclosed_parenthetical_cannot_hide_a_live_line(self):
        """sa.skeptic 212's input: an italic "*(a) ...*" that never closes with ")*" must not
        join the next dated note and swallow the live stale line between them."""
        with tempfile.TemporaryDirectory() as tmp:
            entries = Path(tmp) / "vault" / "agents"
            entries.mkdir(parents=True)
            (entries / "0000cafe.md").write_text(
                "---\nuid: 0000cafe\n---\n*(a) first case and (b) second.*\n\n"
                "Append there; the curator folds at retirement.\n\n*(Aligned 2026-09-28.)*\n",
                encoding="utf-8")
            hits = stale_framing_hits(Path(tmp))
        self.assertEqual(len(hits), 1, hits)


# ── AC6 ──────────────────────────────────────────────────────────────────────────────────
def surface(root: Path, items: list[str], pad: int = 0) -> Path:
    memory = root / "agents" / "fixture" / ".tropo-capsule" / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    body = ("---\nspec_version: \"3.0\"\nagent: fixture\n---\n\n## §Top-of-Mind\n\n"
            + "\n".join(items) + "\n\n## §Topics\n\n- a topic item, never counted\n- another\n")
    if pad:
        body += "\n## §Padding\n\n" + "x" * pad + "\n"
    path = memory / memory_surfaces.AGENT_INDEX
    path.write_text(body, encoding="utf-8")
    return path


def pins(n: int, form: str) -> list[str]:
    if form == "numbered":
        return [f"{i + 1}. pin {i + 1}" for i in range(n)]
    if form == "bullet":
        return [f"- pin {i + 1}" for i in range(n)]
    # mixed: numbered, dash and star bullets, with a ### heading and the non-pin lines between
    out = ["### current pins", "*an italic note, not a pin*", "**a bold line, not a pin**", "---"]
    for i in range(n):
        out.append((f"{i + 1}. pin", f"- pin", f"* pin")[i % 3] + f" {i + 1}")
    return out


def verdict(root: Path) -> tuple[str, int, list[str]]:
    findings, _, defects = validate().check_agent_memory_bound(root)
    entries = [f for f in findings if "§Top-of-Mind" in f]
    if any(f.startswith("[ERROR]") for f in entries):
        return "ERROR", defects, findings
    if any(f.startswith("[WARN]") for f in entries):
        return "WARN", defects, findings
    return "silent", defects, findings


class PinCounter(unittest.TestCase):
    """AC6: every pin counts; ERROR past 15 (a defect), WARN past 12 (never a defect)."""

    def run_case(self, items, pad=0):
        with tempfile.TemporaryDirectory() as tmp:
            surface(Path(tmp), items, pad)
            return verdict(Path(tmp))

    def test_bullet_pins_count(self):
        v, defects, findings = self.run_case(pins(16, "bullet"))
        self.assertEqual((v, defects), ("ERROR", 1), findings)
        self.assertTrue(any("16 entries" in f for f in findings), findings)

    def test_warn_band_adds_no_defect(self):
        for n in (13, 14, 15):
            v, defects, findings = self.run_case(pins(n, "bullet"))
            self.assertEqual((v, defects), ("WARN", 0), (n, findings))

    def test_twelve_is_silent(self):
        v, defects, findings = self.run_case(pins(12, "bullet"))
        self.assertEqual((v, defects), ("silent", 0), findings)

    def test_mixed_fixture_counts_only_pins(self):
        v, defects, findings = self.run_case(pins(12, "mixed"))
        self.assertEqual((v, defects), ("silent", 0), findings)

    def test_pins_under_h3_headings_count(self):
        items = ["### current"] + pins(8, "bullet") + ["### more current"] + pins(8, "bullet")
        v, defects, findings = self.run_case(items)
        self.assertEqual((v, defects), ("ERROR", 1), findings)

    def test_over_32_kb_still_errors(self):
        v, defects, findings = self.run_case(pins(5, "numbered"),
                                             pad=memory_surfaces.SURFACE_HARD_BYTES + 1024)
        self.assertGreaterEqual(defects, 1, findings)
        self.assertTrue(any(f.startswith("[ERROR]") and "bytes" in f for f in findings), findings)

    def test_property_every_count_every_form(self):
        for form in ("numbered", "bullet", "mixed"):
            for n in range(31):
                v, defects, findings = self.run_case(pins(n, form))
                want = ("silent", 0) if n <= 12 else ("WARN", 0) if n <= 15 else ("ERROR", 1)
                self.assertEqual((v, defects), want, (form, n, findings))

    # ── AC6 as amended (A201 ruling 1685; Mike's yes 2026-09-28; recorded on the spec by
    # argus-a202 at 82a8efb90): WHICH surfaces are checked. These live in PinCounter because
    # AC6's command runs this class; the test-spec (f015477b1cf9) names two of them. Every
    # surface with a Top-of-Mind heading is checked whatever its spec_version; a missing one is
    # a WARN; an explicit other version is skipped WITH a line; no heading is a WARN,
    # unclassifiable. Nothing leaves the gate without a line.

    def gate(self, *surfaces: tuple[str, str]):
        with tempfile.TemporaryDirectory() as tmp:
            for agent, text in surfaces:
                raw_surface(Path(tmp), text, agent)
            return validate().check_agent_memory_bound(Path(tmp))

    def test_unversioned_surface_is_checked(self):
        findings, checked, defects = self.gate(("metis-shaped", RULE7_FRONTMATTER + top_of_mind(16)),
                                               ("headingless", RULE7_FRONTMATTER + "## §Topics\n\n- one\n"))
        self.assertEqual((checked, defects), (1, 1), findings)
        self.assertTrue(any(f.startswith("[ERROR]") and "metis-shaped" in f and "16 entries" in f
                            for f in findings), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "metis-shaped" in f and "no readable spec_version" in f
                            for f in findings), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "headingless" in f and "unclassifiable" in f
                            for f in findings), findings)

    def test_explicit_older_version_skipped_with_line(self):
        text = RULE7_FRONTMATTER.replace("agent: fixture\n", 'agent: fixture\nspec_version: "2.0"\n')
        findings, checked, defects = self.gate(("older", text + top_of_mind(16)))
        self.assertEqual((checked, defects), (0, 0), findings)
        skips = [f for f in findings if f.startswith("[INFO]") and "spec_version 2.0" in f
                 and "agents/older/" in f]
        self.assertEqual(len(skips), 1, findings)
        self.assertFalse(any(f.startswith("[ERROR]") for f in findings), findings)

    def test_no_top_of_mind_is_unclassifiable(self):
        findings, checked, defects = self.gate(("fixture", RULE7_FRONTMATTER + "## §Topics\n\n- one\n"))
        self.assertEqual((checked, defects), (0, 0), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "unclassifiable" in f for f in findings),
                        findings)

    def test_v3_surface_without_top_of_mind_keeps_its_size_gate(self):
        text = ('---\nspec_version: "3.0"\nagent: fixture\n---\n\n## §Topics\n\n'
                + "x" * (memory_surfaces.SURFACE_HARD_BYTES + 1024) + "\n")
        findings, checked, defects = self.gate(("fixture", text))
        self.assertEqual((checked, defects), (1, 1), findings)
        self.assertTrue(any(f.startswith("[ERROR]") and "bytes" in f for f in findings), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "unclassifiable" in f for f in findings),
                        findings)

    def test_no_frontmatter_is_checked_like_a_missing_field(self):
        findings, checked, defects = self.gate(("fixture", top_of_mind(16)))
        self.assertEqual((checked, defects), (1, 1), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "no readable spec_version" in f for f in findings),
                        findings)

    def test_dangling_symlink_is_named(self):
        # sa.skeptic 217, note 3: resolve() returns the canonical name, exists() follows the
        # link to nothing, and the surface left the gate without a line.
        with tempfile.TemporaryDirectory() as tmp:
            memory = Path(tmp) / "agents" / "fixture" / ".tropo-capsule" / "memory"
            memory.mkdir(parents=True)
            (memory / memory_surfaces.AGENT_INDEX).symlink_to(Path(tmp) / "nowhere.md")
            findings, checked, defects = validate().check_agent_memory_bound(Path(tmp))
        self.assertEqual((checked, defects), (0, 0), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "dangling symlink" in f for f in findings),
                        findings)

    def test_unreadable_surface_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Path(tmp) / "agents" / "fixture" / ".tropo-capsule" / "memory"
            (memory / memory_surfaces.AGENT_INDEX).mkdir(parents=True)  # exists, cannot be read
            findings, checked, defects = validate().check_agent_memory_bound(Path(tmp))
        self.assertEqual((checked, defects), (0, 0), findings)
        self.assertTrue(any(f.startswith("[WARN]") and "could not be read" in f for f in findings),
                        findings)


#: A surface folded by fold rule 7 (f01543be8238), which keeps only these fields: the shape
#: Metis's surface had when the gate stopped reading it (AC6 as amended).
RULE7_FRONTMATTER = ("---\nagent: fixture\ngeneration: G148\nlast_curated: 2026-09-27\n"
                     "last_curated_generation: G147\nlast_curated_boundary: 10\n"
                     "curated_by: fixture-g147\n---\n\n")


def raw_surface(root: Path, text: str, agent: str = "fixture") -> Path:
    memory = root / "agents" / agent / ".tropo-capsule" / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    path = memory / memory_surfaces.AGENT_INDEX
    path.write_text(text, encoding="utf-8")
    return path


def top_of_mind(n: int) -> str:
    return ("## §Top-of-Mind\n\n" + "\n".join(pins(n, "bullet"))
            + "\n\n## §Topic bank — on demand\n\n- a topic, never counted\n")


# ── AC7 ──────────────────────────────────────────────────────────────────────────────────
BOUNDS = {
    memory_surfaces.SURFACE_HARD_BYTES,
    memory_surfaces.SURFACE_WARN_BYTES,
    memory_surfaces.TOP_OF_MIND_HARD_MAX,
    memory_surfaces.TOP_OF_MIND_TARGET,
}
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.FloorDiv: operator.floordiv, ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.LShift: operator.lshift, ast.RShift: operator.rshift, ast.Mod: operator.mod}


def fold(node):
    """The value of a numeric expression made only of constants, else None (constant folding)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
            and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = fold(node.operand)
        return None if v is None else (-v if isinstance(node.op, ast.USub) else v)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = fold(node.left), fold(node.right)
        if a is None or b is None:
            return None
        try:
            return _OPS[type(node.op)](a, b)
        except Exception:
            return None
    return None


def literal_bounds(nodes) -> list[str]:
    found = []
    for top in nodes:
        for node in ast.walk(top):
            value = fold(node)
            if value is not None and value in BOUNDS:
                found.append(f"line {node.lineno}: {ast.unparse(node) if hasattr(ast, 'unparse') else value} == {value}")
    return found


class BoundsOneHome(unittest.TestCase):
    """AC7: the four bounds live in lib.memory_surfaces only, and the capsule binds the pin cap."""

    def test_no_literal_bounds(self):
        tree = ast.parse(VALIDATE.read_text(encoding="utf-8"))
        func = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                and n.name == "check_agent_memory_bound"]
        self.assertEqual(len(func), 1)
        self.assertEqual(literal_bounds(func), [], "a bound literal in check_agent_memory_bound")
        tree = ast.parse(FRESHNESS.read_text(encoding="utf-8"))
        constants = [n for n in tree.body if isinstance(n, (ast.Assign, ast.AnnAssign))]
        self.assertEqual(literal_bounds(constants), [], "a bound literal in the freshness tool's constants")

    def test_the_gate_reads_the_lib_at_call_time(self):
        v = validate()
        saved = v.memory_surfaces.TOP_OF_MIND_HARD_MAX, v.memory_surfaces.TOP_OF_MIND_TARGET
        try:
            v.memory_surfaces.TOP_OF_MIND_HARD_MAX, v.memory_surfaces.TOP_OF_MIND_TARGET = 4, 3
            with tempfile.TemporaryDirectory() as tmp:
                surface(Path(tmp), pins(5, "bullet"))
                self.assertEqual(verdict(Path(tmp))[:2], ("ERROR", 1))
        finally:
            v.memory_surfaces.TOP_OF_MIND_HARD_MAX, v.memory_surfaces.TOP_OF_MIND_TARGET = saved

    def test_the_freshness_tool_reads_the_lib(self):
        spec = importlib.util.spec_from_file_location("freshness_c7", FRESHNESS)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertEqual(module.BYTE_CEILING, memory_surfaces.SURFACE_HARD_BYTES)

    def test_capsule_states_the_hard_max(self):
        text = CAPSULE.read_text(encoding="utf-8")
        m = re.search(r"§Top-of-Mind\s+—[^\n]*?(\d+)\s*[–-]\s*(\d+)\s+entries", text)
        self.assertIsNotNone(m, "the memory capsule no longer states the Top-of-Mind range")
        self.assertEqual(int(m.group(2)), memory_surfaces.TOP_OF_MIND_HARD_MAX)
        self.assertLessEqual(memory_surfaces.TOP_OF_MIND_TARGET, memory_surfaces.TOP_OF_MIND_HARD_MAX)
        self.assertLess(memory_surfaces.SURFACE_WARN_BYTES, memory_surfaces.SURFACE_HARD_BYTES)


if __name__ == "__main__":
    unittest.main(verbosity=2)
