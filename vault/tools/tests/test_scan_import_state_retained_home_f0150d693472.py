#!/usr/bin/env python3
"""f0150d693472 — the boot scan never reports a retained home as an orphan or a finding (A213 2726; AC14 as amended).

The batch importer retains the unchanged bytes of a replaced legacy sidecar or folder marker under `<folder>/.legacy-sidecars/<path under the folder>`.
That copy is history. The walker, the validator and the folder tool already treat it so. The boot scan (`tropo-scan-import-state.py`) was a fourth reader of the
same fact: it asks about every top-level entry of a Studio, and a retained home at the Studio root read as an `orphan-folder` (or, with a marker in it, a
`governed-folder`), so a replace run left a false anomaly and a `commission-sa-reconciler` recommendation that a user would have to dismiss at every boot.

The cure is the one shared predicate, `lib/legacy_home.in_retained_home`, asked where the scan categorises an entry. The scan stays dependency-tolerant: it loads
the leaf by path and, if it cannot, behaves as it did before this reader existed (a retained home is reported) and still completes: a boot scan never blocks the boot.

    cd vault/tools && python3 -m unittest tests.test_scan_import_state_retained_home_f0150d693472 -v

WHAT TURNS EACH TEST RED (the controls are in test_import_manifest_f0150d693472.py): the predicate returns False, or the scan stops asking it.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
TOOL = TOOLS / "tropo-scan-import-state.py"
HOME = ".legacy-sidecars"


def _scan(tool: Path, root: Path) -> dict:
    proc = subprocess.run([sys.executable, str(tool), "--studio-root", str(root), "--json"], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise AssertionError(f"the scan exited {proc.returncode}: {proc.stderr[-400:]}")
    return json.loads(proc.stdout)


class ARetainedHomeIsNeitherAnOrphanNorAFinding(unittest.TestCase):

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="scan-retained-home-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / ".tropo").mkdir()

    def retained_home(self, *, marker: bool) -> Path:
        """What a replace run leaves at the Studio root: the unchanged bytes of a foreign sidecar, and optionally of a foreign folder marker."""
        inside = self.root / HOME / ".tropo-studio"
        inside.mkdir(parents=True)
        (inside / "old.md.tropo.md").write_text("---\nuid: 0badc0ffee01\n---\n", encoding="utf-8")
        if marker:
            (inside / ".tropo-folder.md").write_text("---\nuid: 0badc0ffee02\n---\n", encoding="utf-8")
        return self.root / HOME

    def live_governed_folder(self) -> None:
        gov = self.root / "gov" / ".tropo-studio"
        gov.mkdir(parents=True)
        (gov / ".tropo-folder.md").write_text("---\nuid: 0badc0ffee03\n---\n", encoding="utf-8")

    def test_a_retained_home_without_a_marker_is_not_an_orphan(self):
        self.retained_home(marker=False)
        result = _scan(TOOL, self.root)
        self.assertEqual(result["orphan_paths"], [], f"the boot scan reported a retained home as an orphan: {result['orphan_paths']}")
        self.assertFalse(result["anomaly_detected"], "the boot scan raised an anomaly for a retained home")
        self.assertEqual(result["trigger_recommendation"], "no-action", "the boot scan recommended a reconcile for a retained home")

    def test_a_retained_home_holding_a_marker_is_not_a_governed_folder(self):
        self.retained_home(marker=True)
        result = _scan(TOOL, self.root)
        self.assertEqual(result["categories"]["governed_folders"], 0, "the boot scan counted a retained home's marker as a governed folder")
        self.assertEqual(result["orphan_paths"], [], f"the boot scan reported a retained home as an orphan: {result['orphan_paths']}")

    def test_a_real_orphan_and_a_live_governed_folder_beside_a_retained_home_are_still_reported(self):
        """The exclusion must not be too wide: a genuine orphan folder is still an anomaly, and a live governed folder still counts."""
        self.retained_home(marker=True)
        self.live_governed_folder()
        (self.root / "real-orphan").mkdir()
        result = _scan(TOOL, self.root)
        self.assertEqual(result["orphan_paths"], ["real-orphan/"], f"the orphan list is not exactly the real orphan: {result['orphan_paths']}")
        self.assertEqual(result["categories"]["governed_folders"], 1,
                         "the governed-folder count is not exactly the one live governed folder: a retained home's marker was counted "
                         "(too many) or the live folder was dropped (too few)")
        self.assertTrue(result["anomaly_detected"], "a real orphan beside a retained home raised no anomaly")

    def test_the_scan_still_completes_when_the_leaf_cannot_be_loaded(self):
        """A boot scan never blocks the boot. The tool copied alone, with no lib/ beside it: it completes, and it falls back to the behaviour it
        had before this reader existed (a retained home is reported). A visible false finding, never a silent pass and never a crash."""
        alone = self.root.parent / (self.root.name + "-tool-alone")
        alone.mkdir()
        self.addCleanup(shutil.rmtree, alone, True)
        shutil.copy2(TOOL, alone / TOOL.name)
        self.assertFalse((alone / "lib").exists(), "FIXTURE DID NOT PLANT: the copied tool has a lib beside it")
        self.retained_home(marker=False)
        result = _scan(alone / TOOL.name, self.root)
        self.assertEqual(result["orphan_paths"], [HOME + "/"],
                         f"without the leaf the scan did not fall back to reporting the home: {result['orphan_paths']}")


if __name__ == "__main__":
    unittest.main()
