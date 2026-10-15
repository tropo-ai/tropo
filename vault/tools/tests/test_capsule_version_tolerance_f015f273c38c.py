#!/usr/bin/env python3
"""check-one's CAPSULE-VERSION honours a capsule's declared compatible versions (f015f273c38c).

Built with ERM B1 (f015e652f0dc), whose AC10 is the first cross-major consumer.

THE RULE. A capsule names the earlier versions whose stamps it still accepts, as an
explicit list: `compatible_capsule_versions: ['4.8']`. The tool never infers
compatibility from version numbers, so the same declaration covers an additive minor bump
and a cross-major adoption (person 1.0 accepting 0.1). A stamp neither current nor
declared still FAILs.

THE SEPARATION. Before this, one grandfather value gated both CAPSULE-VERSION and
MISSING-SECTION. Compatibility now answers CAPSULE-VERSION only; MISSING-SECTION is
gated by grandfathering alone, so an accepted stamp is never a section exemption.

The fixture is the task's own: a task stamped 4.8 under a bound 4.9 capsule that
declares 4.8 compatible, in a scratch Studio built from this tree, judged by the
scratch copy of tropo-check-one.py itself.

    python3 -B vault/tools/tests/test_capsule_version_tolerance_f015f273c38c.py
    python3 -B vault/tools/tests/test_capsule_version_tolerance_f015f273c38c.py --control exact-string-compare
    python3 -B vault/tools/tests/test_capsule_version_tolerance_f015f273c38c.py --control compatibility-exempts-sections
"""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
ROOT = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import template_leg  # noqa: E402
from support_f015e652f0dc import ScratchStudio, control_main  # noqa: E402

TEST_REL = "vault/tools/tests/test_capsule_version_tolerance_f015f273c38c.py"
TASK_CAPSULE = "vault/capsules/tropo-task.capsule.md"
UID = "beef0000c0de"


def _task_text(leg, stamp: str) -> str:
    """A complete task as mint would write it, every REQUIRED slot filled, then stamped."""
    text = template_leg.stamp(leg, uid=UID, date="2026-09-01", author="fixture",
                              activation_uid=None, title="Fixture task for capsule-version tolerance")
    text = re.sub(r"<!--\s*REQUIRED:.*?-->", "filled", text)
    text = re.sub(r"<!--\s*OPTIONAL:.*?-->", "", text)
    text, n = re.subn(r"^capsule_version:.*$", f"capsule_version: '{stamp}'", text, count=1, flags=re.M)
    assert n == 1, "fixture could not stamp capsule_version"
    return text


class CompatibleStampPasses(unittest.TestCase):
    """The task's verification, through the real caller."""

    @classmethod
    def setUpClass(cls):
        cls.studio = ScratchStudio(prefix="capsule-version-tolerance-")
        capsule = cls.studio.root / TASK_CAPSULE
        text = capsule.read_text(encoding="utf-8")
        text, n = re.subn(r"^version: '4\.10'$", "version: '4.9'\ncompatible_capsule_versions: ['4.8']",
                          text, count=1, flags=re.M)
        if n != 1:
            raise AssertionError("fixture could not set the task capsule to 4.9 declaring 4.8")
        capsule.write_text(text, encoding="utf-8")
        regen = cls.studio.run("vault/tools/tropo-generate-mint-registry.py", "--vault-path", ".")
        if regen.returncode != 0:
            raise AssertionError(f"registry regeneration refused: {regen.stderr}")
        cls.leg = template_leg.load_verifier_template(cls.studio.root, "task")

    @classmethod
    def tearDownClass(cls):
        cls.studio.close()

    def check_one(self, text: str):
        self.studio.write_record(f"{UID}.md", text)
        proc = self.studio.run("vault/tools/tropo-check-one.py", UID, "--vault-path", str(self.studio.root))
        return proc.returncode, proc.stdout + proc.stderr

    def test_fixture_is_the_declared_additive_bump(self):
        self.assertEqual(self.leg.capsule_version, "4.9")
        self.assertEqual(self.leg.compatible_versions, ("4.8",))
        self.assertFalse(self.leg.grandfathers("2026-09-01", "4.8"),
                         "the fixture must be after enforcement, or nothing is being tested")

    def test_stamp_declared_compatible_passes_capsule_version(self):
        rc, out = self.check_one(_task_text(self.leg, "4.8"))
        self.assertNotIn("CAPSULE-VERSION", out)
        self.assertEqual(rc, 0, out)

    def test_stamp_declared_compatible_is_still_checked_for_sections(self):
        text = _task_text(self.leg, "4.8")
        cut, n = re.subn(r"^## What to Do\n.*?(?=^## )", "", text, count=1, flags=re.M | re.S)
        self.assertEqual(n, 1)
        rc, out = self.check_one(cut)
        self.assertIn("MISSING-SECTION", out)
        self.assertIn("What to Do", out)
        self.assertNotIn("CAPSULE-VERSION", out)
        self.assertEqual(rc, 1, out)

    def test_undeclared_earlier_stamp_still_fails(self):
        rc, out = self.check_one(_task_text(self.leg, "4.7"))
        self.assertIn("CAPSULE-VERSION — stamped '4.7', bound capsule is '4.9'", out)
        self.assertEqual(rc, 1, out)

    def test_current_stamp_passes(self):
        rc, out = self.check_one(_task_text(self.leg, "4.9"))
        self.assertNotIn("CAPSULE-VERSION", out)
        self.assertEqual(rc, 0, out)


class DeclarationIsExplicit(unittest.TestCase):
    """Nothing is inferred, nothing malformed is coerced."""

    def test_a_capsule_declaring_nothing_accepts_its_own_version_only(self):
        leg = template_leg.load_verifier_template(ROOT, "task")
        self.assertEqual(leg.compatible_versions, ())
        self.assertTrue(leg.accepts_stamp(leg.capsule_version))
        self.assertFalse(leg.accepts_stamp("4.9"))
        self.assertFalse(leg.accepts_stamp("4.8"))

    def test_malformed_declarations_refuse_loudly(self):
        for bad in ([4.8], ["4.8", 4.10], "4.8", ["four"], [None]):
            with self.subTest(bad=bad):
                with self.assertRaises(template_leg.TemplateLegError):
                    template_leg._compatible_versions(
                        {template_leg.COMPATIBLE_VERSIONS_FIELD: bad}, "fixture.capsule.md")

    def test_a_well_formed_declaration_reads_as_written(self):
        self.assertEqual(
            template_leg._compatible_versions(
                {template_leg.COMPATIBLE_VERSIONS_FIELD: ["0.1", "4.10"]}, "fixture.capsule.md"),
            ("0.1", "4.10"))
        self.assertEqual(template_leg._compatible_versions({}, "fixture.capsule.md"), ())


CHECK_ONE = "vault/tools/tropo-check-one.py"

CONTROLS = {
    # The task's own control: restore the exact-string compare.
    "exact-string-compare": (
        "CompatibleStampPasses",
        [(CHECK_ONE,
          'and not leg.accepts_stamp(instance_fm["capsule_version"])',
          'and instance_fm["capsule_version"] != leg.capsule_version')],
        "restores check-one's exact-string CAPSULE-VERSION compare; the declared 4.8 stamp must FAIL",
    ),
    # The defect the task names: one value gating both checks.
    "compatibility-exempts-sections": (
        "CompatibleStampPasses",
        [(CHECK_ONE,
          "    if not grandfathered:\n        found_sections",
          "    if not grandfathered and instance_fm.get(\"capsule_version\") == leg.capsule_version:"
          "\n        found_sections")],
        "lets an accepted earlier stamp skip MISSING-SECTION; the cut section must go unreported",
    ),
}


if __name__ == "__main__":
    _code = control_main(sys.argv, CONTROLS, TEST_REL)
    if _code is not None:
        sys.exit(_code)
    unittest.main()
