#!/usr/bin/env python3
"""Memory-freshness gate tests (f015fcaf29b9 item 8).

The load-bearing case is the NEGATIVE CONTROL the coordination driver
required: an agent whose retirement ceremony never ran — no retired rows in
lineage at all — must still trip the gate. The instrument counts births,
not ceremonies, precisely so a skipped ceremony hides nothing.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "tropo-check-memory-freshness.py"
SLUG = "vela"


def make_studio(tmp: Path, *, born_gens, folded_at, retired_gens=()):
    root = tmp / "studio"
    (root / "vault" / "tools").mkdir(parents=True)
    (root / "agents" / SLUG / ".tropo-capsule" / "memory").mkdir(parents=True)
    rows = []
    for i, gen in enumerate(born_gens):
        rows.append(
            {"t": "born", "gen": gen, "at": f"2026-09-0{i+1}T00:00:00Z", "by": "mike"}
        )
        if gen in retired_gens:
            rows.append(
                {"t": "retired", "gen": gen, "at": f"2026-09-0{i+1}T12:00:00Z"}
            )
    (root / "agents" / SLUG / "lineage.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    frontmatter = (
        "---\nagent: vela\ngeneration: %s\nlast_curated: '2026-09-01'\n---\n"
        % folded_at
        if folded_at
        else "---\nagent: vela\nlast_curated: '2026-09-01'\n---\n"
    )
    (root / "agents" / SLUG / ".tropo-capsule" / "memory" / "agent-memory.md").write_text(
        frontmatter + "\n# memory\n", encoding="utf-8"
    )
    return root


def run_tool(root: Path, *extra):
    return subprocess.run(
        [sys.executable, str(TOOL), "--agent", SLUG, "--studio", str(root), "--json", *extra],
        capture_output=True,
        text=True,
        check=False,
    )


class FreshnessGateTests(unittest.TestCase):
    def test_default_discovers_current_and_legacy_memory_surfaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp), born_gens=["D1", "D2", "D3", "D4"], folded_at="D1")
            home = root / "agents" / SLUG
            home.rename(root / "agents" / "cedar")
            shutil.copytree(root / "agents" / "cedar", root / "agents" / "birch")
            memory = root / "agents" / "birch" / ".tropo-capsule" / "memory"
            (memory / "agent-memory.md").rename(memory / "memory.md")
            (root / "agents" / "empty" / ".tropo-capsule").mkdir(parents=True)
            proc = subprocess.run(
                [sys.executable, str(TOOL), "--studio", str(root), "--json"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual([row["agent"] for row in data["rows"]], ["birch", "cedar"])
            self.assertEqual(data["stale_count"], 2)
            self.assertTrue(data["rows"][0]["surface"].endswith("/memory.md"))
            self.assertTrue(data["rows"][1]["surface"].endswith("/agent-memory.md"))

    def test_empty_studio_has_no_invented_roster(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "vault").mkdir()
            proc = subprocess.run(
                [sys.executable, str(TOOL), "--studio", str(root), "--json"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            # fold_debt_count is f0154b0493ed Step B's key (a fold begun, publishing or unknown and not published).
            self.assertEqual(json.loads(proc.stdout), {"rows": [], "stale_count": 0, "fold_debt_count": 0})
            proc = subprocess.run(
                [sys.executable, str(TOOL), "--studio", str(root), "--agent", "cedar", "--json"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual((row["agent"], row["verdict"]), ("cedar", "no-capsule"))

    def test_claimed_genesis_counts_as_one_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp), born_gens=["D1", "D1", "D2", "D3"], folded_at="D1")
            before = (root / "agents" / SLUG / "lineage.jsonl").read_bytes()
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["generations_since_fold"], 2)
            self.assertNotEqual(row["verdict"], "STALE")
            self.assertEqual((root / "agents" / SLUG / "lineage.jsonl").read_bytes(), before)

    def test_fresh_surface_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(
                Path(tmp), born_gens=["V78", "V79"], folded_at="V79"
            )
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["verdict"], "ok")
            self.assertEqual(row["generations_since_fold"], 0)

    def test_three_generations_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(
                Path(tmp),
                born_gens=["V75", "V76", "V77", "V78"],
                folded_at="V75",
                retired_gens=["V75", "V76", "V77"],
            )
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 1)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["verdict"], "STALE")
            self.assertEqual(row["generations_since_fold"], 3)

    def test_negative_control_skipped_ceremony_still_trips(self):
        """THE required case: no retirement ceremony ever ran — zero retired
        rows in lineage — and the gate still fires. Folding was gated on
        clean retirements; this is the exact blind spot (V76 never formally
        retired; V77 retired with no fold; O36/O37 the same shape).
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(
                Path(tmp),
                born_gens=["V75", "V76", "V77", "V78"],
                folded_at="V75",
                retired_gens=(),  # NO ceremony rows at all
            )
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 1)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["verdict"], "STALE")
            self.assertEqual(row["generations_since_fold"], 3)

    def test_never_folded_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp), born_gens=["V78"], folded_at=None)
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 1)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["verdict"], "never-folded")

    def test_byte_tight_axis_flags_independently_of_generations(self):
        """O38's second axis: bytes-remaining under the capsule error ceiling
        flags a surface that cannot accept its next pin even when the
        generations axis is quiet (talos live: 2 gens, 1995 bytes)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(Path(tmp), born_gens=["V78", "V79"], folded_at="V79")
            mem = root / "agents" / SLUG / ".tropo-capsule" / "memory" / "agent-memory.md"
            body = "\n".join("# padding line %d some extra width to cross the byte threshold" % i for i in range(680))
            mem.write_text(mem.read_text() + "\n" + body + "\n", encoding="utf-8")
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 1)
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["verdict"], "BYTE-TIGHT")
            self.assertLess(row["bytes_remaining"], 2048)
            self.assertEqual(row["generations_since_fold"], 0)

    def test_fold_generation_missing_from_lineage_is_unresolvable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = make_studio(
                Path(tmp), born_gens=["V78", "V79"], folded_at="V60"
            )
            proc = run_tool(root)
            self.assertEqual(proc.returncode, 0)  # unresolvable warns, not gates
            row = json.loads(proc.stdout)["rows"][0]
            self.assertEqual(row["verdict"], "unresolvable")


#: A PINNED lineage snapshot (C7 AC5): committed with the test, never the live lineage,
#: which moves with every birth. Five births, the shape of Metis G143 -> G147.
PINNED_LINEAGE = [
    {"t": "born", "gen": "G143", "at": "2026-09-19T00:00:00Z", "by": "mike"},
    {"t": "born", "gen": "G144", "at": "2026-09-20T00:00:00Z", "by": "mike"},
    {"t": "born", "gen": "G145", "at": "2026-09-21T00:00:00Z", "by": "mike"},
    {"t": "born", "gen": "G146", "at": "2026-09-22T00:00:00Z", "by": "mike"},
    {"t": "born", "gen": "G147", "at": "2026-09-23T00:00:00Z", "by": "mike"},
]


def pinned_studio(tmp: Path, frontmatter: str) -> Path:
    root = tmp / "studio"
    (root / "vault" / "tools").mkdir(parents=True)
    memory = root / "agents" / SLUG / ".tropo-capsule" / "memory"
    memory.mkdir(parents=True)
    (root / "agents" / SLUG / "lineage.jsonl").write_text(
        "\n".join(json.dumps(r) for r in PINNED_LINEAGE) + "\n", encoding="utf-8")
    (memory / "agent-memory.md").write_text(
        "---\nagent: vela\n" + frontmatter + "last_curated: '2026-09-20'\n---\n\n# memory\n",
        encoding="utf-8")
    return root


class FoldGenerationTruth(unittest.TestCase):
    """C7 f0151ea6799c AC5: generations-since-fold counts from the FOLD's generation.

    A sweep that folds another agent's surface writes the LIVE generation into
    `generation:` (the V84 sweep: G143 -> G147 while the fold moved G143 -> G146), so
    reading `generation:` reports a surface as freshly folded when it is not.
    """

    def row(self, frontmatter: str) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_tool(pinned_studio(Path(tmp), frontmatter))
            self.assertIn(proc.returncode, (0, 1), proc.stdout + proc.stderr)
            return json.loads(proc.stdout)["rows"][0]

    def test_stale_count_from_fold_generation(self):
        # live generation G147 in generation:, fold at G144: three births since the fold
        row = self.row("generation: G147\nlast_curated_generation: G144\n")
        self.assertEqual(row["generations_since_fold"], 3)
        self.assertEqual(row["verdict"], "STALE")
        self.assertEqual(row["folded_at_generation"], "G144")
        self.assertEqual(row["fold_generation_basis"], "last_curated_generation")
        self.assertFalse(row["approximate"])
        self.assertNotIn("approximate", row["detail"])

    def test_fallback_is_labelled_approximate(self):
        row = self.row("generation: G145\n")
        self.assertEqual(row["generations_since_fold"], 2)
        self.assertTrue(row["approximate"])
        self.assertIn("approximate", row["fold_generation_basis"])
        self.assertIn("approximate", row["detail"])

    def test_inline_comment_does_not_make_it_unreadable(self):
        row = self.row("generation: G147  # the live generation, written by a sweep\n"
                       "last_curated_generation: G146  # folded after the close\n")
        self.assertNotEqual(row["verdict"], "unresolvable", row["detail"])
        self.assertEqual(row["folded_at_generation"], "G146")
        self.assertEqual(row["generations_since_fold"], 1)

    def test_a_quoted_value_keeps_its_hash(self):
        # YAML starts a comment only at a '#' after whitespace, and never inside quotes
        row = self.row("last_curated_generation: 'G14#6'\n")
        self.assertEqual(row["folded_at_generation"], "G14#6")
        self.assertEqual(row["verdict"], "unresolvable")   # no such generation: read, not mangled


if __name__ == "__main__":
    unittest.main(verbosity=2)
