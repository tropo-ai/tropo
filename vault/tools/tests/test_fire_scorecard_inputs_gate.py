#!/usr/bin/env python3
"""The pre-outward-fire roster cannot lose a gate quietly, and a gate's failure
class is reported as it happened.

This file tested the `fire-scorecard-inputs` gate. dev-spec f01509d2252a AC9
replaced that gate, with fire-receipt-set and fire-authorization, by `fire-proof`
(Mike, "Q1. Yes", via Argus A183, 2026-09-17), so the classes that read a run
journal's orchestrator moment are gone. Two mechanisms this file also proved did
not depend on that gate and stay: the roster refuses to build without a declared
verifier, and `_gate_verifier` tells a refusal from an operational error.
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[3]
TOOLS = STUDIO_ROOT / "vault" / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import release_gates  # noqa: E402

_pub_spec = importlib.util.spec_from_file_location(
    "publisher_under_test", TOOLS / "tropo-publish-release.py")
publisher = importlib.util.module_from_spec(_pub_spec)
sys.modules["publisher_under_test"] = publisher
_pub_spec.loader.exec_module(publisher)

_preflight_spec = importlib.util.spec_from_file_location(
    "preflight_under_test", TOOLS / "tropo-release-preflight.py")
preflight = importlib.util.module_from_spec(_preflight_spec)
sys.modules["preflight_under_test"] = preflight
_preflight_spec.loader.exec_module(preflight)

GATE = "fire-proof"


class TheGateIsRegisteredAndCannotBeSilentlyDropped(unittest.TestCase):
    """Not `GATE in table` alone — that a name maps to SOMETHING is a weaker
    claim than that the roster refuses to build without it, which is the
    actual mechanism protecting against a quiet removal."""

    def test_the_gate_is_one_of_the_pre_outward_fire_verifiers(self):
        table = publisher._pre_outward_fire_verifiers(release_gates)
        self.assertIn(GATE, table)

    def test_the_gate_is_a_row_on_the_declared_roster(self):
        roster_ids = {row[0] for row in preflight.PRE_OUTWARD_FIRE_ROSTER}
        self.assertIn(GATE, roster_ids)

    def test_building_the_registry_without_this_verifier_raises_loudly(self):
        """The regression this class exists to prevent: a future refactor
        that drops the gate from the verifiers dict must not silently
        exclude it from the fire phase — it must refuse to build a registry
        at all."""
        table = dict(publisher._pre_outward_fire_verifiers(release_gates))
        del table[GATE]
        with self.assertRaises(preflight.ReleaseGateError):
            preflight.register_pre_outward_fire_gates(preflight.GateRegistry(), table)

    def test_a_stray_verifier_not_on_the_roster_also_raises(self):
        table = dict(publisher._pre_outward_fire_verifiers(release_gates))
        table["not-a-real-gate-id"] = table[GATE]
        with self.assertRaises(preflight.ReleaseGateError):
            preflight.register_pre_outward_fire_gates(preflight.GateRegistry(), table)

    def test_the_full_registry_registers_all_eleven_gates_including_this_one(self):
        table = publisher._pre_outward_fire_verifiers(release_gates)
        registry = preflight.register_pre_outward_fire_gates(preflight.GateRegistry(), table)
        self.assertIn(GATE, registry)
        self.assertEqual(len(registry), len(preflight.PRE_OUTWARD_FIRE_ROSTER))


class TheGateDistinguishesRefusalFromOperationalError(unittest.TestCase):
    """`_gate_verifier` maps PublishError -> VERDICT_REFUSED and any other
    exception -> VERDICT_ERROR. These are different signals to an operator
    (a refusal names a cure; an error means the check itself broke)."""

    def test_a_publish_error_is_reported_as_refused(self):
        def raises_publish_error(ctx):
            raise publisher.PublishError("deliberately refused for this test")

        verifier = publisher._gate_verifier(release_gates, "probe-gate", raises_publish_error)
        outcome = verifier({})
        self.assertEqual(outcome.verdict, release_gates.VERDICT_REFUSED)
        self.assertIn("deliberately refused", outcome.detail)

    def test_an_unexpected_exception_is_reported_as_an_operational_error_not_a_refusal(self):
        def raises_type_error(ctx):
            raise TypeError("a bug, not a business refusal")

        verifier = publisher._gate_verifier(release_gates, "probe-gate", raises_type_error)
        outcome = verifier({})
        self.assertEqual(outcome.verdict, release_gates.VERDICT_ERROR)
        self.assertNotEqual(outcome.verdict, release_gates.VERDICT_REFUSED)

    def test_a_subprocess_timeout_is_also_reported_as_an_operational_error(self):
        import subprocess

        def raises_timeout(ctx):
            raise subprocess.TimeoutExpired(cmd=["x"], timeout=5)

        verifier = publisher._gate_verifier(release_gates, "probe-gate", raises_timeout)
        outcome = verifier({})
        self.assertEqual(outcome.verdict, release_gates.VERDICT_ERROR)
        self.assertIn("timed out", outcome.detail)

    def test_a_clean_return_is_reported_as_pass_with_the_detail_preserved(self):
        def passes(ctx):
            return "all clear"

        verifier = publisher._gate_verifier(release_gates, "probe-gate", passes)
        outcome = verifier({})
        self.assertEqual(outcome.verdict, release_gates.VERDICT_PASS)
        self.assertEqual(outcome.detail, "all clear")


if __name__ == "__main__":
    unittest.main()
