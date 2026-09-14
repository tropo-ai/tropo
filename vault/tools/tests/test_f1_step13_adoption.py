#!/usr/bin/env python3
"""F1 step 13 — adoption: candidate-only evidence becomes one attested run-bound receipt.

Built in pieces against the T69 build plan's row 13 and Argus's step 13 decisions
(t76-steps13-14-decisions.md). This module grows with the step: first the
discovery manifest (decision 1), then the writer, the readers and the walker.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_f1_step11_scenario_checker as s11  # noqa: E402  (the passing evidence fixture)

TRIGGER = TOOLS / "tropo-candidate-rehearsal.py"
DIGEST = s11.DIGEST


def _load():
    spec = importlib.util.spec_from_file_location("f1_s13_rehearsal", TRIGGER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["f1_s13_rehearsal"] = module
    spec.loader.exec_module(module)
    return module


class TheAttemptsManifest(unittest.TestCase):
    """Decision 1: a per-run reference manifest to retained artifacts. Relative
    evidence locations resolve against the manifest; the registered hash is kept and
    checked; a missing, moved, unhashed or changed artifact is named, never dropped."""

    @classmethod
    def setUpClass(cls):
        cls.cr = _load()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="f1-s13-manifest-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.run_dir = self.tmp / "pipeline-runs" / "run-1"
        self.run_dir.mkdir(parents=True)
        self.ev = s11.Evidence(self.cr, self.tmp / "attempts" / "a1" / "artifacts")
        self.ev.write(self.ev.record)
        self.record_sha = hashlib.sha256(
            (self.ev.root / self.cr.SCENARIO_RECORD_NAME).read_bytes()).hexdigest()

    def attempt(self, **over) -> dict:
        row = {
            "attempt_id": "a1", "candidate_sha256": DIGEST,
            "scenario_version": self.cr.SCENARIO_VERSION, "coverage": self.cr.COVERAGE_FRESH_CONTEXT,
            "passed": True, "adapter_kind": "real", "status": "completed",
            "started_at": "2026-09-13T09:00:00Z", "completed_at": "2026-09-13T10:00:00Z",
            "executor": "codex-session-7f3a",
            "evidence_dir": "../../attempts/a1/artifacts", "record_sha256": self.record_sha,
        }
        row.update(over)
        return row

    def manifest(self, *attempts) -> Path:
        path = self.run_dir / self.cr.ATTEMPTS_MANIFEST_NAME
        path.write_text(json.dumps({"schema_version": 1, "attempts": list(attempts)}), encoding="utf-8")
        return path

    def selection(self, attempts):
        return self.cr.select_reusable(attempts, candidate_sha256=DIGEST,
                                       scenario_version=self.cr.SCENARIO_VERSION,
                                       required_coverage=self.cr.COVERAGE_FRESH_CONTEXT)

    def test_a_relative_evidence_dir_resolves_against_the_manifest_and_the_hash_is_kept(self):
        loaded = self.cr.load_attempts(str(self.manifest(self.attempt())))
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0]["evidence_dir"], str(self.ev.root))
        self.assertEqual(loaded[0]["record_sha256"], self.record_sha, "the registered hash is retained, not recomputed")
        self.assertNotIn("artifact_problem", loaded[0])
        chosen, rejected = self.selection(loaded)
        self.assertEqual(chosen["attempt_id"], "a1")
        self.assertEqual(rejected, [])

    def test_an_absolute_evidence_dir_stays_where_it_points(self):
        loaded = self.cr.load_attempts(str(self.manifest(self.attempt(evidence_dir=str(self.ev.root)))))
        self.assertEqual(loaded[0]["evidence_dir"], str(self.ev.root))
        self.assertNotIn("artifact_problem", loaded[0])

    def test_a_missing_moved_unhashed_or_changed_artifact_is_named_and_rejected(self):
        cases = {
            "moved": (self.attempt(evidence_dir="../../attempts/elsewhere/artifacts"), "is missing or moved"),
            "no record": (self.attempt(evidence_dir="../../attempts/a1"), "holds no scenario-record.json"),
            "unhashed": (self.attempt(record_sha256=""), "no record_sha256"),
            "changed": (self.attempt(record_sha256="e" * 64), "changed after the attempt was recorded"),
        }
        loaded = self.cr.load_attempts(str(self.manifest(*(row for row, _ in cases.values()))))
        self.assertEqual(len(loaded), 4, "nothing is dropped")
        chosen, rejected = self.selection(loaded)
        self.assertIsNone(chosen)
        self.assertEqual(len(rejected), 4, rejected)
        for (label, (_row, expected)), reason in zip(cases.items(), rejected):
            with self.subTest(label=label):
                self.assertIn("artifact_problem", str(loaded[list(cases).index(label)]))
                self.assertIn(expected, reason)
                self.assertIn("a reference to nothing is not", reason)

    def test_an_attempt_with_no_evidence_reference_is_the_triggers_original_shape(self):
        row = self.attempt()
        del row["evidence_dir"]
        del row["record_sha256"]
        loaded = self.cr.load_attempts(str(self.manifest(row)))
        self.assertNotIn("evidence_dir", loaded[0])
        self.assertNotIn("artifact_problem", loaded[0])
        chosen, _ = self.selection(loaded)
        self.assertEqual(chosen["attempt_id"], "a1", "evaluation still reuses it; adoption is where an artifact is required")

    def test_other_bytes_are_still_named_first(self):
        """The counterexample order is preserved: other bytes before a missing artifact."""
        loaded = self.cr.load_attempts(str(self.manifest(
            self.attempt(candidate_sha256="d" * 64, evidence_dir="../../nowhere"))))
        _chosen, rejected = self.selection(loaded)
        self.assertIn("different bytes", rejected[0])
        self.assertNotIn("missing or moved", rejected[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
