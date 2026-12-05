#!/usr/bin/env python3
"""f015093c1119, Argus A219's ruling of 24 October 2026: the frozen copy of the studio-memory tier is 45 full private pins, and
`vault/tools/` ships to customers wholesale, so (1) the ship manifest rules that folder DENY, (2) the tests that read it skip, by
name, where it is absent, and (3) a built box is proven to carry none of it.

This file holds (1) and (2) and runs where the folder exists (the source Studio). Part (3), the built box, is in
test_ship_manifest.py (`FrozenTierStaysOut`), which builds a real box. Mike's rule it serves: private material never ships
silently. Everything here is report-only: it reads the manifest and runs a copy of a test module in a scratch tree, and writes
nothing in the Studio.

    python3 -B vault/tools/tests/test_frozen_tier_not_shipped_f015093c1119.py
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import ship_verdict as sv  # noqa: E402

FOLDER_REL = "vault/tools/tests/fixtures/frozen_tier_f015093c1119"
FROZEN = ROOT / FOLDER_REL
MANIFEST = ROOT / "vault" / "files" / "b2e7d4a9.md"
FOLDER_ROW = FOLDER_REL + "/: DENY"
MAIN_TEST = "test_rule_trigger_f015dcf61b39.py"
CONTROL_TEST = "test_rule_trigger_frozen_input_f015093c1119.py"

_TMP = []


def _scratch() -> Path:
    path = Path(tempfile.mkdtemp(prefix="frozen-not-shipped-"))
    _TMP.append(path)
    return path


def setUpModule():
    """This file proves the SOURCE Studio's ship manifest. The manifest record does not ship, so in a box this file skips, by name."""
    if not MANIFEST.is_file():
        raise unittest.SkipTest("the ship manifest (vault/files/b2e7d4a9.md) is not in this tree, so this is not the source Studio; "
                                "these tests run there only")


def tearDownModule():
    for path in _TMP:
        shutil.rmtree(path, ignore_errors=True)


def frozen_files() -> list:
    """Every file in the frozen folder, as a Studio-relative posix path."""
    return sorted(p.relative_to(ROOT).as_posix() for p in FROZEN.rglob("*") if p.is_file())


def resolver_for(manifest_text: str):
    """A resolver over a scratch Studio holding only this manifest text (no index: the manifest alone rules these paths)."""
    studio = _scratch()
    (studio / "vault" / "files").mkdir(parents=True)
    (studio / "vault" / "files" / "b2e7d4a9.md").write_text(manifest_text, encoding="utf-8")
    return sv.build_resolver(str(studio))


class ManifestRulesTheFolderOut(unittest.TestCase):
    """(1) the ship manifest, read the way the build reads it, rules every file of the frozen tier DENY."""

    def test_premise_the_folder_is_here_and_is_not_empty(self):
        self.assertTrue(FROZEN.is_dir(), "the frozen tier folder is missing from the source Studio: this file proves nothing")
        self.assertGreaterEqual(len(frozen_files()), 46, "the frozen tier is the index plus 45 entries plus a manifest")

    def test_the_real_manifest_rules_every_frozen_file_deny_by_the_folder_row(self):
        resolver = resolver_for(MANIFEST.read_text(encoding="utf-8"))
        files = frozen_files()
        self.assertTrue(files, "no frozen files were found; the loop below would pass on nothing")
        wrong = []
        for rel in files:
            decision = resolver.resolve(rel)
            if decision.verdict != sv.DENY or decision.grain != "folder":
                wrong.append((rel, decision.verdict, decision.grain))
        self.assertEqual([], wrong[:5], f"{len(wrong)} of {len(files)} frozen file(s) are not ruled DENY by a folder row")

    def test_the_folder_row_is_the_mechanism(self):
        """Control: the same manifest with the row taken out ships every frozen file, through the wholesale `vault/tools/` rule.
        Without this, the test above would pass for a reason other than the row."""
        text = MANIFEST.read_text(encoding="utf-8")
        self.assertEqual(1, text.count(FOLDER_ROW + "\n") + text.count(FOLDER_ROW + " "),
                         "the manifest must hold the folder row exactly once (the control strips it)")
        stripped = "\n".join(line for line in text.splitlines() if not line.startswith(FOLDER_REL + "/:")) + "\n"
        self.assertNotEqual(text, stripped, "the control removed nothing")
        resolver = resolver_for(stripped)
        shipping = [rel for rel in frozen_files() if resolver.resolve(rel).verdict == sv.SHIP_AS_IS]
        self.assertEqual(len(frozen_files()), len(shipping),
                         "without its row the frozen tier must ship through vault/tools/ (else the row is not what keeps it out)")

    def test_the_row_is_no_wider_than_the_folder(self):
        """The pair: a sibling fixture, and a folder whose name only STARTS like this one, still ship."""
        resolver = resolver_for(MANIFEST.read_text(encoding="utf-8"))
        for rel in ("vault/tools/tests/fixtures/tier_membership_f015dcf61b39.json",
                    FOLDER_REL + "_other/anything.json",
                    "vault/tools/tests/test_rule_trigger_f015dcf61b39.py"):
            with self.subTest(path=rel):
                self.assertEqual(sv.SHIP_AS_IS, resolver.resolve(rel).verdict,
                                 f"{rel} must still ship: the DENY row is for the frozen folder only")


class SkipsByNameWhenAbsent(unittest.TestCase):
    """(2) in a tree where the folder is absent (a customer's box), the tests that read it skip with a reason that names the folder,
    instead of erroring on a missing file. The scratch Studio is made of links to this Studio's top-level entries, except
    `vault/tools`: that one is a folder of links too, but with the two test modules copied for real (so they compute their paths
    inside the scratch Studio) and without the frozen folder."""

    @classmethod
    def setUpClass(cls):
        cls.box = _scratch()
        for entry in ROOT.iterdir():
            if entry.name not in ("vault", ".git"):
                os.symlink(entry, cls.box / entry.name)
        vault = cls.box / "vault"
        vault.mkdir()
        for entry in (ROOT / "vault").iterdir():
            if entry.name != "tools":
                os.symlink(entry, vault / entry.name)
        cls.tools = vault / "tools"
        cls.tests = cls.tools / "tests"
        cls.fixtures = cls.tests / "fixtures"
        cls.fixtures.mkdir(parents=True)
        for entry in TOOLS.iterdir():
            if entry.name != "tests":
                os.symlink(entry, cls.tools / entry.name)
        for entry in (TOOLS / "tests").iterdir():
            if entry.name != "fixtures" and entry.name not in (MAIN_TEST, CONTROL_TEST):
                os.symlink(entry, cls.tests / entry.name)
        for entry in (TOOLS / "tests" / "fixtures").iterdir():
            if entry.name != FROZEN.name:
                os.symlink(entry, cls.fixtures / entry.name)
        for name in (MAIN_TEST, CONTROL_TEST):
            shutil.copy(TOOLS / "tests" / name, cls.tests / name)
        assert not (cls.fixtures / FROZEN.name).exists()

    def run_in_box(self, name, *classes):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
        return subprocess.run([sys.executable, "-B", str(self.tests / name), "-v", *classes], cwd=str(self.box), env=env,
                              capture_output=True, text=True, timeout=900)

    def assert_skipped_by_name(self, name):
        proc = self.run_in_box(name)
        text = proc.stderr + proc.stdout
        self.assertEqual(0, proc.returncode, "a box without the folder must not fail this file:\n" + text[-1200:])
        self.assertIn("skipped=", text, "the file must report a skip, not pass quietly:\n" + text[-600:])
        self.assertNotIn("errors=", text, "the file errored instead of skipping:\n" + text[-1200:])
        self.assertNotIn("failures=", text, "the file failed instead of skipping:\n" + text[-1200:])
        self.assertIn("frozen_tier_f015093c1119", text, "the skip reason must name the folder that is absent:\n" + text[-600:])

    def test_the_rule_trigger_tests_skip_and_name_the_folder(self):
        self.assert_skipped_by_name(MAIN_TEST)

    def test_the_control_tests_skip_the_same_way(self):
        self.assert_skipped_by_name(CONTROL_TEST)

    def test_with_the_folder_present_the_main_file_runs_and_does_not_skip(self):
        """The pair: the same scratch Studio with the folder linked back in. The classes that read the tier run, none is skipped, all
        pass. (Two classes, not the whole file: the others read the live digest and the files its links name, which a scratch Studio
        of links does not always hold; the control file makes the same cut.)"""
        os.symlink(FROZEN, self.fixtures / FROZEN.name)
        try:
            proc = self.run_in_box(MAIN_TEST, "FrozenTierBytes", "MembershipFrozen")
        finally:
            os.unlink(self.fixtures / FROZEN.name)
        text = proc.stderr + proc.stdout
        self.assertEqual(0, proc.returncode, text[-1200:])
        self.assertNotIn("skipped=", text, "the folder was present and the file still skipped:\n" + text[-600:])
        ran = re.findall(r"Ran (\d+) tests?", text)
        self.assertTrue(ran, text[-400:])
        self.assertGreaterEqual(int(ran[-1]), 4, f"the two classes ran only {ran[-1]} tests with the folder present")


if __name__ == "__main__":
    unittest.main()
