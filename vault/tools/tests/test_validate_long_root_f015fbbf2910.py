#!/usr/bin/env python3
"""f015fbbf2910 — the done-spec substrate check gives one verdict wherever the Studio lives.

THE DEFECT, found by argus-a197 on 2026-09-27. In a throwaway clone under a long scratchpad
path, check_committed_substrate_resolves_at_done crashed with `OSError: [Errno 63] File name
too long`. On the same commit in the primary it completed. be1979b6 carries flattened
committed_substrate strings (`target: vault/tools/... change_class: AMENDED description:
'...'`, up to 920 characters). The classifier called each one a path because it has a slash,
and joined to a deep root it passed PATH_MAX. The check stopped for every spec, not only
the one bad record.

    cd vault/tools && python3 -B -m unittest tests.test_validate_long_root_f015fbbf2910 -v

WHAT TURNS IT RED: tests/mutate_validate_long_root_f015fbbf2910.py --all. Each mutation
there names the test it must turn red and the pair that must stay green.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location("validator_long_root", TOOLS / "tropo-validate.py")
validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validator)

#: be1979b6's shape: a mapping flattened into one string, slashes inside its prose, so
#: each component stays under NAME_MAX while the whole passes PATH_MAX under a deep root.
FLATTENED = ("target: vault/tools/tropo-mint-uid.py change_class: AMENDED description: 'S8 "
             + "PREFIXED-MINT walk/" * 40 + "'")
#: A plausible path: no flattened mapping, under _SANE_TARGET_MAX, and absent. Under a
#: root that leaves RESERVE characters below PATH_MAX, it passes the limit.
PLAUSIBLE = "vault/tools/" + "a" * 70 + "/" + "b" * 70 + ".py"
RESERVE = 60


def _deep_root(base: Path) -> Path:
    """A directory whose absolute path ends RESERVE characters under PATH_MAX, built from
    components under NAME_MAX, so it can be created and its vault/files written."""
    limit = os.pathconf(str(base.parent), "PC_PATH_MAX")
    name_max = os.pathconf(str(base.parent), "PC_NAME_MAX")
    root, i = base, 0
    while len(str(root)) < limit - RESERVE:
        room = limit - RESERVE - len(str(root)) - 1
        root = root / f"d{i}-{'x' * name_max}"[:max(1, min(name_max - 1, room))]
        i += 1
    root.mkdir(parents=True)
    return root


class _Studios(unittest.TestCase):
    """The same done dev-spec in two Studios: one at a short root, one at a deep root."""

    def setUp(self):
        base = Path(tempfile.mkdtemp(prefix="lr-")).resolve()
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        self.short = base / "short"
        self.short.mkdir()
        try:
            self.deep = _deep_root(base / "deep")
        except (OSError, ValueError) as exc:
            self.skipTest(f"cannot build a root near this filesystem's PATH_MAX: {exc}")
        self.assertGreater(len(str(self.deep)) + 1 + len(PLAUSIBLE),
                           os.pathconf(str(base), "PC_PATH_MAX"),
                           "fixture premise: the plausible target passes PATH_MAX only when deep")
        self.assertLess(len(str(self.short)) + 1 + len(PLAUSIBLE),
                        os.pathconf(str(base), "PC_PATH_MAX"),
                        "fixture premise: the short root stays under PATH_MAX")

    def studio(self, root: Path, targets) -> Path:
        files = root / "vault" / "files"
        files.mkdir(parents=True)
        (root / "vault" / "00-index.jsonl").write_text("", encoding="utf-8")
        lines = ["uid: aaaa1111", "type: dev-spec", "status: done", "capsule_version: '1.9'",
                 "created: '2026-09-01'", "committed_substrate:"]
        for target in targets:
            lines += [f"  - target: {target!r}", "    change_class: NEW", "    description: x"]
        (files / "aaaa1111.md").write_text("---\n" + "\n".join(lines) + "\n---\n\n# x\n",
                                           encoding="utf-8")
        return root

    def check(self, root: Path):
        """A raise is the defect, so it fails by assertion, never by error."""
        try:
            findings, _checked, errors = validator.check_committed_substrate_resolves_at_done(root)
        except Exception as exc:
            self.fail(f"the check raised {type(exc).__name__}: {exc}")
        return findings, errors


class TheVerdictDoesNotDependOnWhereTheStudioLives(_Studios):

    def test_a_flattened_entry_reads_the_same_at_a_short_and_a_deep_root(self):
        """The spec's pair: be1979b6's shape completes at both roots, with identical findings."""
        short = self.check(self.studio(self.short, [FLATTENED]))
        deep = self.check(self.studio(self.deep, [FLATTENED]))
        self.assertEqual(short, deep, "the verdict changed with the root's length")
        findings, errors = deep
        self.assertEqual(errors, 1, findings)
        self.assertTrue(any(line.startswith("[ERROR] aaaa1111") and FLATTENED in line
                            for line in findings), findings)

    def test_a_plausible_path_that_overflows_only_when_deep_is_named_not_raised(self):
        """What to Do 1: an OSError from the probe reads as not resolving, and says why."""
        short_findings, short_errors = self.check(self.studio(self.short, [PLAUSIBLE]))
        deep_findings, deep_errors = self.check(self.studio(self.deep, [PLAUSIBLE]))
        self.assertEqual(short_errors, deep_errors, "the grade changed with the root's length")
        errors = lambda findings: [line for line in findings if line.startswith("[ERROR]")]
        self.assertEqual(errors(short_findings), errors(deep_findings))
        self.assertTrue(any(PLAUSIBLE in line for line in errors(deep_findings)), deep_findings)
        named = [line for line in deep_findings if "could not check" in line]
        self.assertEqual(len(named), 1, deep_findings)
        self.assertIn(PLAUSIBLE, named[0])
        self.assertIn("OSError", named[0])
        self.assertFalse(any("could not check" in line for line in short_findings), short_findings)


class TheClassifier(unittest.TestCase):

    def classify(self, target: str) -> str:
        return validator._classify_substrate_target(target)

    def test_a_flattened_mapping_is_malformed(self):
        self.assertEqual(self.classify(FLATTENED), "malformed")
        self.assertEqual(self.classify(
            "target: index-uid-integrity change_class: FIX-CLUSTER description: 'S7'"), "malformed")

    def test_a_flattened_planned_annotation_is_malformed(self):
        """Already unresolved as a 'path' that is no file; now named for what it is."""
        self.assertEqual(self.classify("planned identifier: vault/tools/lib/distiller.py"),
                         "malformed")
        self.assertEqual(self.classify("planned: vault/files/0f06a8b5.md (paired test-spec)"),
                         "malformed")

    def test_a_target_longer_than_any_path_component_is_malformed(self):
        self.assertEqual(self.classify("vault/" + "a/" * 130), "malformed")

    def test_real_paths_uids_and_planned_identifiers_are_unchanged(self):
        self.assertEqual(self.classify(PLAUSIBLE), "path")
        self.assertEqual(self.classify("vault/tools/tropo-validate.py"), "path")
        self.assertEqual(self.classify(".tropo/capsules/"), "path")
        self.assertEqual(self.classify("README.md"), "path")
        self.assertEqual(self.classify("https://github.com/tropo-ai/tropo"), "path")
        self.assertEqual(self.classify("f015fbbf2910"), "uid")
        self.assertEqual(self.classify("index-uid-integrity"), "planned")


if __name__ == "__main__":
    unittest.main()
