#!/usr/bin/env python3
"""F1 build-plan step 6 — the freeze binds the policy: the wiring and the one sentence.

Design note: agents/talos/.tropo-capsule/workspace/t76/f1/step6-design.md (Talos T76,
2026-09-13). The behavioural cases (18–23) live in f1_s6_cases and run under AC7's
command; case 19 lives in the freeze tool's own suite. This module pins WIRING:

  * the freeze door builds its event through the one builder
    (`release_package.package_frozen_payload`), decides criterion 4 through the
    one reconciler (`reconcile_existing_freeze`), and checks the frozen policy on
    retry through S2's `assert_policy_unchanged` — the three functions
    `test_every_gate_has_a_caller` declared S6 would wire, in its own words;
  * the DRIFTED recovery sentence has ONE home (`release_applicability.
    drift_recovery`): the engine delegates to it and the freeze door passes it,
    so the operator reads the same sentence at both surfaces;
  * the fire door is NOT yet on it (step 7's), and that is a named fact here,
    not a forgotten one — flip the assertion in the same change that wires it.

    python3 -B vault/tools/tests/test_f1_step6_frozen_policy.py
"""
from __future__ import annotations

import ast
import importlib.util
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from lib import release_applicability as ra  # noqa: E402

FREEZE = TOOLS / "tropo-freeze-release-candidate.py"
PUBLISH = TOOLS / "tropo-publish-release.py"
ENGINE = TOOLS / "9e7003b1.py"
CALLER_GATE = TESTS_DIR / "test_every_gate_has_a_caller.py"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_source(path: Path, name: str) -> str:
    text = _source(path)
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"{path.name} defines no {name}")


def _engine():
    spec = importlib.util.spec_from_file_location("f1_s6_engine", ENGINE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class TheDoorIsWiredToTheThreeDeclaredFunctions(unittest.TestCase):
    def test_the_event_body_goes_through_the_one_builder(self):
        body = _function_source(FREEZE, "_frozen_event_body")
        self.assertIn("release_package.package_frozen_payload(", body)
        self.assertIn("release_package.ReleaseIdentity(", body)
        main = _function_source(FREEZE, "main")
        self.assertIn("_frozen_event_body(", main)
        self.assertNotIn('identity["package_sha256"] =', main,
                         "the inline second shape is gone")

    def test_criterion_four_is_decided_by_the_one_reconciler(self):
        decide = _function_source(FREEZE, "decide")
        self.assertIn("release_package.reconcile_existing_freeze(", decide)
        self.assertNotIn("if frozen_sha != rehashed:", decide,
                         "the door's own copy of the same-bytes rule is gone")

    def test_the_retry_pass_checks_the_frozen_policy_through_s2(self):
        decide = _function_source(FREEZE, "decide")
        self.assertIn("release_verify.assert_policy_unchanged(", decide)
        self.assertIn("policy_binding_sha256", decide)
        self.assertIn("_supersede_command(", decide)

    def test_the_frozen_block_is_the_locks_own_mapping(self):
        """Argus's C1: the stored mapping, verified, not the key names rebuilt
        with a newer live version map."""
        decide = _function_source(FREEZE, "decide")
        self.assertIn("_bound_policy_mapping(bound.run_frontmatter)", decide)
        self.assertNotIn("release_verify.policy_binding(selection)", decide)
        self.assertIn("release_verify.assert_policy_unchanged(bound_mapping, selection)", decide)
        self.assertLess(decide.index("assert_policy_unchanged(bound_mapping, selection)"),
                        decide.index("assert_ready_to_freeze("),
                        "the between-lock-and-freeze control runs before the receipt gate")

    def test_the_caller_gate_no_longer_declares_them_unwired(self):
        gate = _source(CALLER_GATE)
        start = gate.index("DECLARED_UNWIRED = {")
        end = gate.index("\n}\n", start)
        declared = gate[start:end]
        for name in ("package_frozen_payload", "reconcile_existing_freeze",
                     "assert_policy_unchanged"):
            self.assertNotIn(f'"{name}":', declared,
                             f"{name} now has a production caller and must not be declared unwired")


class TheRecoverySentenceHasOneHome(unittest.TestCase):
    FM = {"release_plan_uid": "f0150p1an123"}

    def test_the_engine_delegates_to_the_library(self):
        source = _function_source(ENGINE, "_policy_drift_recovery")
        self.assertIn("drift_recovery(", source)
        self.assertNotIn("Recovery: if run.jsonl", source,
                         "the sentence itself no longer lives in the engine")

    def test_the_engine_and_the_library_print_the_same_sentence(self):
        engine = _engine()
        sentence = engine._policy_drift_recovery(self.FM)
        self.assertEqual(
            sentence,
            ra.drift_recovery(self.FM, lock_tool="python3 vault/tools/tropo-lock-release-plan.py"))
        self.assertIn("--release-plan-uid f0150p1an123 --abandon", sentence)

    def test_the_library_names_the_placeholders_never_invents_them(self):
        sentence = ra.drift_recovery({})
        self.assertIn("--release-plan-uid <release-plan-uid>", sentence)
        self.assertIn("<who decides>", sentence)
        self.assertIn("<why the policy changed>", sentence)

    def test_the_freeze_door_passes_the_recovery(self):
        helper = _function_source(FREEZE, "_bound_selection")
        self.assertIn("recovery=release_applicability.drift_recovery(", helper)

    def test_the_fire_door_passes_the_same_recovery(self):
        """Argus's step 6 decisions approved "the publish helper call as a narrow
        wording/parity update": the fire door's `bound_selection` call passes the
        one sentence too. Fire authorization is untouched by it."""
        publish = _function_source(PUBLISH, "require_ac7_receipt_set")
        self.assertIn("recovery=release_applicability.drift_recovery(", publish)


class TheWalkPreparesTheFreezeThroughTheOneWriter(unittest.TestCase):
    """Argus's C3: automatic preparation lives in the walk's execution path,
    asks the engine writer once per pending exclusion under the walk's actor,
    and never runs on a dry walk."""

    RUNNER = TOOLS / "tropo-release-run.py"

    def test_the_walk_drives_the_engine_writer_only_when_executing(self):
        walk = _function_source(self.RUNNER, "walk")
        self.assertIn("held is not None and execute and _pending_policy_exclusion(", walk)
        self.assertIn('drive(context, "apply-policy-skip", instrument)', walk)
        self.assertNotIn("apply_policy_skip(", walk, "the walk asks the engine, it never imports the writer")

    def test_only_a_pending_exclusion_is_prepared(self):
        source = _function_source(self.RUNNER, "_pending_policy_exclusion")
        self.assertIn('"POLICY_PENDING"', source)
        self.assertIn("apply-policy-skip", source)

    def test_the_driver_carries_the_walks_actor(self):
        driver = _function_source(self.RUNNER, "_drive_runtime")
        self.assertIn('"--actor", ctx.actor', driver)


class TheUndisclosedExclusionNamesItsWriter(unittest.TestCase):
    def test_the_door_appends_the_engine_command(self):
        decide = _function_source(FREEZE, "decide")
        self.assertIn("_policy_skip_command(", decide)
        command = _function_source(FREEZE, "_policy_skip_command")
        self.assertIn("apply-policy-skip", command)
        self.assertIn("9e7003b1.py --activation-uid", command)


if __name__ == "__main__":
    unittest.main()
