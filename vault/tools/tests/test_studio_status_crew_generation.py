"""tropo-studio-status — crew resolution reads the GENERATION, not the clock.

metis-g133, 2026-09-14, self-heal caught at her own boot: the status report told
her vela was RETIRED while vela V82 was live and the crew brief said so. The
resolver compared the newest `born` against the newest `retired` by timestamp,
so a predecessor's late-written retirement (V81 recovered and stamped 10:28,
eight hours after V82 was born at 02:54) retired the successor on the report.

Each case below changes verdict when the generation match is removed — case 1
returns RETIRED under the old timestamp comparison, which is the defect.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_SPEC = importlib.util.spec_from_file_location("tropo_studio_status", TOOLS / "tropo-studio-status.py")
SS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SS)


def crew(tmp, slug, events):
    """Write one agent's lineage into a temp studio and read its crew line."""
    home = Path(tmp) / "agents" / slug
    home.mkdir(parents=True)
    with open(home / "lineage.jsonl", "w") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")
    prev = SS.ROOT
    try:
        SS.ROOT = tmp
        _, lines = SS.section_crew()
    finally:
        SS.ROOT = prev
    return [ln for ln in lines if slug in ln][0]


class CrewGenerationResolution(unittest.TestCase):
    def test_late_predecessor_retirement_does_not_retire_the_successor(self):
        # the vela shape: V82 born, then V81's retirement written hours later
        with tempfile.TemporaryDirectory() as tmp:
            line = crew(tmp, "vela", [
                {"t": "born", "gen": "V81", "at": "2026-09-01T09:00:00Z"},
                {"t": "born", "gen": "V82", "at": "2026-09-13T02:54:38Z", "model": "claude-opus-5"},
                {"t": "retired", "gen": "V81", "at": "2026-09-13T10:28:07Z"},
            ])
        self.assertIn("ACTIVE", line)
        self.assertIn("V82", line)

    def test_an_agent_whose_current_generation_retired_is_retired(self):
        with tempfile.TemporaryDirectory() as tmp:
            line = crew(tmp, "argus", [
                {"t": "born", "gen": "A180", "at": "2026-09-13T14:39:20Z"},
                {"t": "retired", "gen": "A180", "at": "2026-09-14T20:05:08Z"},
            ])
        self.assertIn("RETIRED", line)

    def test_successor_born_after_a_clean_retirement_is_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            line = crew(tmp, "metis", [
                {"t": "born", "gen": "G132", "at": "2026-09-13T19:33:36Z"},
                {"t": "retired", "gen": "G132", "at": "2026-09-14T20:04:45Z"},
                {"t": "born", "gen": "G133", "at": "2026-09-14T20:14:00Z", "model": "claude-opus-5"},
            ])
        self.assertIn("ACTIVE", line)
        self.assertIn("G133", line)

    def test_lineage_without_generations_falls_back_to_timestamps(self):
        # legacy/backfilled files carry no `gen`; the old comparison still rules
        with tempfile.TemporaryDirectory() as tmp:
            line = crew(tmp, "stratus", [
                {"t": "born", "at": "2026-05-01T00:00:00Z"},
                {"t": "retired", "at": "2026-05-09T00:00:00Z"},
            ])
        self.assertIn("RETIRED", line)


if __name__ == "__main__":
    unittest.main()
