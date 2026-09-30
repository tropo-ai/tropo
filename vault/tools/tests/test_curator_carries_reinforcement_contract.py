#!/usr/bin/env python3
"""The shipped memory curator carries memory.capsule v1.6's reinforcement contract.

WHY THIS FILE EXISTS (argus-a205, 2026-09-30). The v1.102 curator sync (894f50488)
copied the agents/sa class over vault/session-agents/50c0bdce.md, and the agents/sa
copy had forked before the July amendment of LOCKED dev-spec 47c26a60. The shipped
class lost the reinforcement rules. test_memory_reinforcement went red, but only by
luck: removing six of the seven restored rules one at a time left that suite GREEN,
because its regexes are satisfied elsewhere in the file (the provenance note, or
Phase 6 prose). This file names each capsule rule the curator must carry (reinforcement v1.6 and surface v1.1), with the
capsule line it comes from. Removing any one of them turns this suite red.

Both homes are checked while the class lives in two (f0152c1b6846): the shipped
vault/session-agents copy and the agents/sa copy that dispatch reads.
"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOMES = (
    ROOT / "vault" / "session-agents" / "50c0bdce.md",
    ROOT / "agents" / "sa" / "sa.memory-curator" / "sa.memory-curator.md",
)
CAPSULE = ROOT / "vault" / "capsules" / "tropo-memory.capsule.md"

# memory.capsule v1.6 (dev-spec 47c26a60) rule -> the text the curator must carry.
CONTRACT = {
    "the reinforce_signal term (capsule §Score, reinforce_signal)":
        "log10(max(reinforcement_count, 1)) / log10(reinforce_cap)",
    "the five-term composite score (capsule §Score, w_reinforce)":
        "w_reinforce · reinforce_signal",
    "the increment on a ratified MERGE, += merged + 1 (capsule curator-mutable fields)":
        "(M.reinforcement_count or 0) + 1",
    "the deduplicated reinforced_by lineage (capsule curator-mutable fields)":
        "S.reinforced_by = dedup(",
    "REJECT and DEFER change neither field (capsule: incremented on a human-ratified MERGE only)":
        "A `REJECT` or `DEFER` merge touches NEITHER field",
    "the merged-away entry is archived, not destroyed":
        "archived, not destroyed",
    "the curator never auto-increments":
        "**Auto-increment `reinforcement_count` (v1.1).**",
    # memory.capsule §Surface Schema (v1.1, Memory v3.0), restored by argus-a205 on metis-g149's review
    "Phase 8 authors the agent-memory.md surface (A7)":
        "**Agent scope: author `agent-memory.md` (curator write lane, A7).**",
    "the A3 boundary advances and the jsonl is never modified":
        "set `last_curated_boundary` to the current end of `agent-memories.jsonl`. The jsonl itself is never modified.",
    "the episodic log is never cleared (A3)":
        "- **Clear `agent-memories.jsonl`.**",
    "the Living-Transfer section is a mirror of the per-generation letter (A6b)":
        "a MIRROR of the letter whose canonical home is `agents/<slug>/transfers/<GEN>.md` (A6b)",
}

# The capsule itself must still state the rules this file enforces; if the capsule
# changes, this contract is re-derived rather than silently diverging.
CAPSULE_ANCHORS = (
    "reinforce_signal = min( log10(max(reinforcement_count, 1)) / log10(reinforce_cap), 1.0 )",
    "w_reinforce · reinforce_signal(reinforcement_count)",
    "incremented on a human-ratified MERGE only (`+= merged.reinforcement_count + 1`)",
)


class CapsuleStillStatesTheContract(unittest.TestCase):
    def test_capsule_anchors_present(self):
        text = CAPSULE.read_text(encoding="utf-8")
        for anchor in CAPSULE_ANCHORS:
            with self.subTest(anchor=anchor[:40]):
                self.assertIn(anchor, text, "memory.capsule changed: re-derive CONTRACT from it")


class CuratorCarriesTheContract(unittest.TestCase):
    def test_every_home_carries_every_rule(self):
        for home in HOMES:
            text = home.read_text(encoding="utf-8")
            for rule, needle in CONTRACT.items():
                with self.subTest(home=home.parent.name, rule=rule):
                    self.assertIn(needle, text, f"{home.relative_to(ROOT)} is missing: {rule}")

    def test_the_two_homes_agree(self):
        a, b = (h.read_bytes() for h in HOMES)
        self.assertEqual(a, b, "the two curator copies differ; one fact in two homes (f0152c1b6846)")


if __name__ == "__main__":
    unittest.main()
