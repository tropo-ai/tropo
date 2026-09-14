#!/usr/bin/env python3
"""The publisher's real fire journal feeds the PREFLIGHT sequence stage.

The 2026-08-31 filename mismatch was followed by a folder mismatch: the build
run's journal carries lock-static rows, while run_fire_preflight writes beside
versioned publish state. Exercise both production functions, not matching path
literals or a hand-written fixture pretending to be the producer.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from lib import release_bindings, release_gates  # noqa: E402


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, TOOLS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


RELEASE = _load("preflight_seam_release", "tropo-release.py")
PUBLISHER = _load("preflight_seam_publisher", "tropo-publish-release.py")
PREFLIGHT = PUBLISHER._load_release_preflight()


class PreflightEvidenceNameParity(unittest.TestCase):
    def setUp(self):
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory(
            prefix="preflight-seam-", dir="/tmp"))).resolve()
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()
        self.version = "9.8.7"
        self.identity = {"activation_uid": "fixture-activation"}
        self.state = {"version": self.version, **self.identity,
                      "staged_sha": "fixture-commit", "clone_dir": str(self.root / "clone"),
                      "remote": "fixture-remote"}
        self.stack.enter_context(patch.object(PUBLISHER.tropo_roots, "RELEASES_DIR",
                                             self.root / "releases"))
        self.stack.enter_context(patch.object(PUBLISHER, "_load_release_preflight",
                                             return_value=PREFLIGHT))
        self.stack.enter_context(patch.object(RELEASE, "_load_wired_publisher",
                                             return_value=PUBLISHER))
        # This suite owns only this stage. Earlier release stages and the
        # outward fire retain their own harnesses and are never invoked here.
        self.stack.enter_context(patch.object(release_bindings, "MACRO_SEQUENCE",
                                             [{"stage": "PREFLIGHT"}]))
        self.stack.enter_context(patch.object(PUBLISHER.subprocess, "run",
                                             side_effect=AssertionError("unexpected subprocess")))
        self.stack.enter_context(patch.object(PUBLISHER.urllib.request, "urlopen",
                                             side_effect=AssertionError("unexpected network")))
        self.stack.enter_context(patch.object(PUBLISHER, "_confirm_tty",
                                             side_effect=AssertionError("unexpected confirmation")))
        # Preserve the actual roster, context, registry, outcome aggregation,
        # evidence writer and path resolver. Only external judgments are fakes.
        self.verifiers = {}
        for gate_id, *_ in PREFLIGHT.PRE_OUTWARD_FIRE_ROSTER:
            self.verdict(gate_id, PREFLIGHT.VERDICT_PASS)
        self.stack.enter_context(patch.object(PUBLISHER, "_pre_outward_fire_verifiers",
                                             return_value=self.verifiers))

    def verdict(self, gate_id, verdict):
        self.verifiers[gate_id] = lambda context: PREFLIGHT.GateOutcome(
            gate_id, verdict, "fixture verdict")

    def produce(self, expected=0, version=None):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(PUBLISHER.run_fire_preflight(version or self.version, self.state), expected)
        return PUBLISHER._state_path(version or self.version).parent / release_gates.PREFLIGHT_EVIDENCE_FILENAME

    def consume(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            result = RELEASE._fire_sequence_gate(self.run_dir, self.root, self.identity,
                                                 version=self.version)
        return result, out.getvalue()

    def assert_remedy(self, message):
        self.assertIn("tropo-publish-release.py preflight", message)
        self.assertIn("--version 9.8.7", message)
        self.assertIn("--activation-uid fixture-activation", message)

    def test_actual_publisher_evidence_is_seen_outside_the_build_run(self):
        produced = self.produce()
        self.assertTrue(produced.is_file())
        self.assertNotEqual(produced.parent, self.run_dir)
        self.assertFalse((self.run_dir / release_gates.PREFLIGHT_EVIDENCE_FILENAME).exists())
        rows = [json.loads(line) for line in produced.read_text().splitlines()]
        self.assertEqual({row["gate_id"] for row in rows}, set(self.verifiers))
        result, output = self.consume()
        self.assertIsNone(result)
        self.assertNotIn("WARN", output)

    def test_missing_publisher_journal_warns_and_names_real_producer(self):
        result, output = self.consume()
        self.assertIsNone(result)
        self.assertIn("[WARN]", output)
        self.assertIn("no fire precondition observed", output)
        self.assertIn(str(PUBLISHER._state_path(self.version).parent), output)
        self.assert_remedy(output)

    def test_lock_static_in_build_run_is_not_fire_evidence(self):
        registry = PREFLIGHT.build_registry()
        release_gates.write_evidence(self.run_dir, "lock-static",
                                    registry.run_phase("lock-static", {}), registry)
        result, output = self.consume()
        self.assertIsNone(result)
        self.assertIn("no fire precondition observed", output)
        self.assert_remedy(output)

    def test_refused_real_producer_evidence_refuses_and_names_gate(self):
        self.verdict("fire-gh-auth", PREFLIGHT.VERDICT_REFUSED)
        produced = self.produce(expected=2)
        result, output = self.consume()
        self.assertIsNotNone(result)
        self.assertEqual(result[0], RELEASE.EXIT_REFUSED)
        self.assertIn("fire-gh-auth", result[1])
        self.assertIn(str(produced), result[1])
        self.assert_remedy(result[1])

    def test_newer_pass_cures_older_refusal(self):
        self.verdict("fire-gh-auth", PREFLIGHT.VERDICT_REFUSED)
        self.produce(expected=2)
        self.verdict("fire-gh-auth", PREFLIGHT.VERDICT_PASS)
        self.produce()
        self.assertEqual(self.consume(), (None, ""))

    def test_newer_refusal_overrules_older_pass(self):
        self.produce()
        self.verdict("fire-gh-auth", PREFLIGHT.VERDICT_REFUSED)
        self.produce(expected=2)
        result, _ = self.consume()
        self.assertIsNotNone(result)
        self.assertEqual(result[0], RELEASE.EXIT_REFUSED)
        self.assertIn("fire-gh-auth", result[1])

    def test_other_version_cannot_supply_this_versions_evidence(self):
        self.produce(version="9.8.6")
        result, output = self.consume()
        self.assertIsNone(result)
        self.assertIn("no fire precondition observed", output)
        self.assert_remedy(output)

    def test_non_fire_rows_in_release_folder_warn(self):
        registry = PREFLIGHT.build_registry()
        release_gates.write_evidence(PUBLISHER._state_path(self.version).parent,
                                    "lock-static", registry.run_phase("lock-static", {}), registry)
        result, output = self.consume()
        self.assertIsNone(result)
        self.assertIn("NONE from pre-outward-fire", output)
        self.assert_remedy(output)

    def test_unreadable_rows_are_unknown_not_a_refusal(self):
        produced = self.produce()
        for malformed in ("not json\n", "null\n", '{"phase":"pre-outward-fire"}\n'):
            with self.subTest(malformed=malformed):
                produced.write_text(malformed)
                result, output = self.consume()
                self.assertIsNone(result)
                self.assertIn("[WARN]", output)
                self.assertIn("no fire precondition observed", output)
                self.assert_remedy(output)

    def test_operational_evidence_warns_instead_of_claiming_a_pass(self):
        self.verdict("fire-gh-auth", PREFLIGHT.VERDICT_ERROR)
        self.produce(expected=3)
        result, output = self.consume()
        self.assertIsNone(result)
        self.assertIn("did not establish a pass", output)
        self.assertIn("fire-gh-auth", output)
        self.assert_remedy(output)

    def test_no_second_filename_literal_addresses_an_artifact(self):
        offenders = []
        for path in TOOLS.rglob("*.py"):
            if path.name == Path(__file__).name:
                continue
            for lineno, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
                if "preflight-journal.jsonl" in line and not line.strip().startswith("#"):
                    offenders.append(f"{path.relative_to(TOOLS)}:{lineno}: {line.strip()}")
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
