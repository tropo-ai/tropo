#!/usr/bin/env python3
"""f015064996f3, the first-hand pass: four behaviours the builder's tests left unpinned (Talos T107, 2026-10-06).

Each was found by a partial-regression control that the builder's two test files and the update-manifest suite
let through, then closed here with a test that is red under that mutation:

  VA2 / VA4  the validator's enum was RETYPED from a literal into a composition (`{...} | private set`), and no test
             asserts that `internal`, `argo-reference`, `ship` or `external` still pass: drop any one and the 2,696
             `argo-reference` records of this Studio (the most common value) become defects, with nothing red.
  UM2        the update catalog's non-string guard: a release record whose scope is a YAML list or mapping crashed
             `scope in frozenset` (unhashable) before the guard; nothing fed it one.
  PU8        the publisher's warning must name each held record by its OWN uid. The builder's fixtures name files
             `<slug>-<uid>.md`, so a warning that dropped the uid still printed it through the file name.

Loaded through the builder's own modules (their fixtures and loaders), so a change to either is one change.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent)]

import test_private_scope_f015064996f3 as scope_tests  # noqa: E402
import test_publish_holds_private_f015064996f3 as publish_tests  # noqa: E402


def setUpModule():
    scope_tests.setUpModule()
    publish_tests.setUpModule()


# the five values the validator's own comment defines, and the one type `external` is legal on
DEFINED = ("ship", "argo-reference", "private", "argo-private", "internal")


class EveryDefinedScopeValueIsStillLegal(scope_tests._Vault):

    def test_an_ordinary_record_in_each_defined_value_is_clean(self):
        for n, value in enumerate(DEFINED):
            self.plant(f"91c80000010{n}.md", scope_tests.record(f"91c80000010{n}", f"extraction_scope: {value}\n"))
        self.plant("91c800000109.md", scope_tests.record("91c800000109", "extraction_scope: external\n",
                                                         rtype="external-artifact"))
        findings, checked, defects = scope_tests.validator.check_extraction_scope_values(self.root)
        self.assertEqual(checked, len(DEFINED) + 1)
        self.assertEqual((findings, defects), ([], 0))

    def test_a_working_copy_in_each_defined_value_passes_the_enum(self):
        values = DEFINED + ("external",)
        for n, value in enumerate(values):
            uid = f"91c80000020{n}"
            self.plant(f"{uid}.md", scope_tests.WORKING_COPY.format(uid=uid, h="0" * 64, scope=value))
        findings, checked, _defects = scope_tests.validator.check_working_copy_schema(self.root)
        self.assertEqual(checked, len(values), findings)
        self.assertEqual([f for f in findings if "extraction_scope=" in f], [])

    def test_the_two_checks_still_flag_a_value_nobody_defined(self):
        """The other direction: the enum is a list, not a wildcard."""
        self.plant("91c800000301.md", scope_tests.record("91c800000301", "extraction_scope: secret\n"))
        self.plant("91c800000302.md", scope_tests.WORKING_COPY.format(uid="91c800000302", h="0" * 64, scope="secret"))
        ordinary, _c, ordinary_defects = scope_tests.validator.check_extraction_scope_values(self.root)
        working, _c2, _d2 = scope_tests.validator.check_working_copy_schema(self.root)
        # the ordinary check reads every record in vault/files, the working copy included: both are named
        self.assertEqual(ordinary_defects, 2, ordinary)
        for uid in ("91c800000301", "91c800000302"):
            self.assertTrue(any(uid in f and "extraction_scope='secret'" in f for f in ordinary), ordinary)
        self.assertTrue(any("91c800000302" in f and "extraction_scope='secret'" in f for f in working), working)


RELEASE = scope_tests.RELEASE


class TheUpdateCatalogToleratesAScopeThatIsNotAString(scope_tests._Vault):

    def test_a_list_or_mapping_scope_does_not_crash_the_catalog(self):
        for uid, version, scope in (("91c800000401", "9.8.1", "extraction_scope: [ship, private]\n"),
                                    ("91c800000402", "9.8.2", "extraction_scope: {a: private}\n"),
                                    ("91c800000403", "9.8.3", "extraction_scope: ship\n")):
            self.plant(f"{uid}.md", RELEASE.format(uid=uid, version=version, scope=scope))
        catalog = scope_tests.update_manifest.load_release_catalog(self.files)    # must not raise
        self.assertIn("9.8.3", [row["release_version"] for row in catalog])


class TheWarningNamesTheRecordByItsOwnUid(publish_tests._Team):

    def test_a_file_name_that_does_not_carry_the_uid_still_gets_the_uid_in_the_warning(self):
        team = publish_tests.make_team_vault(self.tmp / "team")
        publish_tests.write_record(team, "salary-review.md", "c0000099", "private")
        publish_tests.write_record(team, "board-notes.md", "c0000098", "argo-private")
        publish_tests.commit_all(team)
        _receipt, err = self.run_publish(team)
        for uid, name in (("c0000099", "salary-review.md"), ("c0000098", "board-notes.md")):
            with self.subTest(uid=uid):
                line = next((ln for ln in err.splitlines() if name in ln), "")
                self.assertIn(uid, line, err)


if __name__ == "__main__":
    unittest.main()
