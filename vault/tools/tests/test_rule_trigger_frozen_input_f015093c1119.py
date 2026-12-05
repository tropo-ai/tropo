#!/usr/bin/env python3
"""f015093c1119 — the rule-trigger tests read the frozen tier and never the live studio memory.

THE DEFECT. test_rule_trigger_f015dcf61b39.py tests slice 1b's MECHANISM (the renderer, the rule trigger, the writers), but built its
input from the live tier and the live pin entries and compared it to text frozen in the test. Every pin Mike ratified is a legitimate
change to those live files, and the file read it as a regression: on 14 October it was 29 tests with 8 red, all three causes ratified
changes, and it stayed red after each one until someone triaged it again.

THE CONTROL, AS A TEST (Argus A218's, in the task): in a scratch copy of the Studio, ADD a row to the live tier and CHANGE every live
pin entry; the file stays green, because it no longer reads either. Four runs of the real file in a decoy Studio:

  (a) the decoy as it is                      -> green          (the premise: the decoy itself is sound)
  (b) the live tier and every live entry poisoned -> green      (the live files are not read)
  (c) one FROZEN entry's front matter edited  -> red, and FrozenTierBytes names it   (the run does follow what it should read)
  (d) a stray file dropped into the frozen entries -> red, and FrozenTierBytes names it

Without (a), (c) and (d), (b) could pass because the run read nothing at all.

WHAT IS RUN. The classes that take their input from the tier: FrozenTierBytes, MembershipFrozen, RatifiedAdditionKept,
OneRendererEveryWriter, PinsKeepTheirWords, RuleReadAsYaml, and ObligationMapComplete's mapping test. NOT run, and said so:
DigestShape and ObligationMapComplete's at-need test read the live DIGEST and the real files its links name, which a decoy does not
hold; the digest is the thing those tests are about.

Controls: mutate_rule_trigger_frozen_f015093c1119.py.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
TARGET = "test_rule_trigger_f015dcf61b39.py"
FROZEN = "vault/tools/tests/fixtures/frozen_tier_f015093c1119"
RUN = ["FrozenTierBytes", "MembershipFrozen", "RatifiedAdditionKept", "OneRendererEveryWriter", "PinsKeepTheirWords", "RuleReadAsYaml",
       "ObligationMapComplete.test_every_mapping_lands_on_lines_that_are_in_the_new_content"]
#: What the decoy needs from the real Studio besides vault/tools: the digest (read, not tested here), the writers AC5 tests, and the
#: shared scripts tropo-validate.py imports.
BORROWED = (".tropo/boot-digest.md", "vault/skills/tropo-memory-write.md", "agents/sa/sa.memory-curator/sa.memory-curator.md",
            "vault/session-agents/50c0bdce.md")


def setUpModule():
    """Argus A219's ruling on f015093c1119: the frozen tier is not in the release box, so where it is absent this file skips, by name
    (it copies the folder into its decoys and would error on a missing one)."""
    if not (ROOT / FROZEN / "MANIFEST.json").is_file():
        raise unittest.SkipTest(f"the frozen studio-memory tier ({FROZEN}/) is not in this tree: it holds full private pins, so the "
                                f"release box does not carry it; these tests run in the source Studio only")


class Decoy:
    def __init__(self, case: unittest.TestCase):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(os.path.realpath(tmp.name)) / "studio"
        shutil.copytree(TOOLS, self.root / "vault" / "tools", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(ROOT / ".tropo" / "scripts", self.root / ".tropo" / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        for relative in BORROWED:
            (self.root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / relative, self.root / relative)
        self.frozen = self.root / FROZEN
        self.memory = self.root / ".tropo-studio" / "memory"
        (self.memory / "entries").mkdir(parents=True)
        # The decoy's "live" studio memory starts as a plain copy of the frozen tier: same bytes, so run (a) is the file as it stands.
        shutil.copy2(self.frozen / "memory-current.md", self.memory / "memory-current.md")
        for entry in (self.frozen / "entries").glob("*.md"):
            shutil.copy2(entry, self.memory / "entries" / entry.name)

    def poison_live(self):
        """Add a row to the live tier, and replace EVERY live entry with one that is visibly wrong. Built from the frozen files,
        not from this Studio's live ones, so the control means the same wherever it runs."""
        index = self.memory / "memory-current.md"
        text = index.read_text(encoding="utf-8")
        marker = "\n- "
        assert text.count(marker) > 1, "the frozen tier has no rows to put a poison row before"
        index.write_text(text.replace(
            marker, "\n- 2099-01-01 · [A pin nobody ratified](entries/f0150000dead.md) · feedback · POISON, a live row no test may read.\n\n- ", 1),
            encoding="utf-8")
        poisoned = 0
        for entry in (self.memory / "entries").glob("*.md"):
            entry.write_text(f"---\nuid: {entry.stem}\ntitle: POISON\nrule: \"**POISON** → the live entry, which no test may read.\"\n---\n"
                             "POISON body.\n", encoding="utf-8")
            poisoned += 1
        assert poisoned > 40, f"only {poisoned} live entries were poisoned"
        return poisoned

    def edit_a_frozen_entry(self):
        """A front-matter-only change to one frozen entry (its `score:`): no other assertion reads that field, so only the manifest
        check can see it. Most entries carry no title, so a title is not the thing to edit."""
        for entry in sorted((self.frozen / "entries").glob("*.md")):
            text = entry.read_text(encoding="utf-8")
            if text.count("\nscore: ") == 1:
                entry.write_text(text.replace("\nscore: ", "\nscore: 9", 1), encoding="utf-8")
                return entry.name
        raise AssertionError("no frozen entry carries a single score line to edit")

    def drop_a_stray_file(self):
        (self.frozen / "entries" / "f0150000beef.md").write_text("---\nuid: f0150000beef\n---\nnot in the manifest\n", encoding="utf-8")

    def run(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["PYTHONPATH"] = os.pathsep.join([str(self.root), str(self.root / "vault" / "tools")])
        return subprocess.run([sys.executable, "-B", str(self.root / "vault" / "tools" / "tests" / TARGET), *RUN],
                              cwd=self.root, env=env, capture_output=True, text=True, timeout=600)


class ReadsNoLiveTier(unittest.TestCase):
    def test_the_verdict_follows_the_frozen_files_and_never_the_live_ones(self):
        decoy = Decoy(self)

        clean = decoy.run()
        self.assertEqual(0, clean.returncode, "(a) the decoy itself is not sound: " + clean.stderr[-1500:])
        self.assertIn("OK", clean.stderr)

        poisoned = decoy.poison_live()
        live_index = (decoy.memory / "memory-current.md").read_text(encoding="utf-8")
        self.assertIn("POISON", live_index, "the poison row did not go in")
        after = decoy.run()
        self.assertEqual(0, after.returncode,
                         f"(b) with the live tier and {poisoned} live entries poisoned the file went red, so something still reads them: "
                         + after.stderr[-2500:])

    def test_a_change_to_the_frozen_files_turns_it_red_and_names_the_guard(self):
        edited_decoy = Decoy(self)
        edited = edited_decoy.edit_a_frozen_entry()
        red = edited_decoy.run()
        self.assertNotEqual(0, red.returncode, f"(c) editing frozen entry {edited} changed no verdict")
        self.assertIn("FAIL: test_every_file_is_the_bytes_the_manifest_names_and_there_are_no_others", red.stderr)
        self.assertIn("(__main__.FrozenTierBytes)", red.stderr)

        stray_decoy = Decoy(self)
        stray_decoy.drop_a_stray_file()
        red = stray_decoy.run()
        self.assertNotEqual(0, red.returncode, "(d) a stray file beside the frozen entries changed no verdict")
        self.assertIn("(__main__.FrozenTierBytes)", red.stderr)


if __name__ == "__main__":
    unittest.main()
