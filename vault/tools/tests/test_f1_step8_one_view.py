#!/usr/bin/env python3
"""F1 build-plan step 8 — one selected-node view, and the local fake named for what it is.

Design note: agents/talos/.tropo-capsule/workspace/t76/f1/step8-design.md (Talos T76,
2026-09-13); plan-board row 8 ("Runner, bindings and facade see one selected-node view; no
filtered second profile; local-fake rehearsal named distinctly from the three-agent scenario").

  * ONE VIEW — every production walk takes the profile WHOLE (`load_profile`) and consults
    applicability only through the engine's projection; no production module builds a
    `ReleaseProfile` by filtering steps on claims (the two test helpers that do are named);
    the facade's fire-sequence gate refuses STEPS only on `failed` and names `not_applicable`
    nodes as the bound policy's exclusions.
  * THE LOCAL FAKE, NAMED — `tropo-release.py rehearse` calls itself the SAGA rehearsal
    against local fakes everywhere an operator reads it; the fire's rehearsal gate says "saga
    rehearsal card"; and a saga card offered as `release-harness` evidence is refused by the
    qualification reader BY NAME, as is the fake adapter's self-declared output.

    python3 -B vault/tools/tests/test_f1_step8_one_view.py
"""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TOOLS = TESTS_DIR.parent
for _path in (str(TOOLS), str(TESTS_DIR)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from lib import release_verify as rv  # noqa: E402

RUNNER = TOOLS / "tropo-release-run.py"
FACADE = TOOLS / "tropo-release.py"
PROFILE = TOOLS / "lib" / "release_profile.py"
BINDINGS = TOOLS / "lib" / "release_bindings.py"
PUBLISH = TOOLS / "tropo-publish-release.py"
BUILD = TOOLS / "tropo-build-release.py"

RUN = "f0158a4c0001"
DIGEST = "a" * 64


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _function_source(path: Path, name: str) -> str:
    text = _source(path)
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node) or ""
    raise AssertionError(f"{path.name} defines no {name}")


class OneSelectedNodeView(unittest.TestCase):
    """No production module builds a second, filtered profile."""

    PRODUCTION = (RUNNER, FACADE, PUBLISH, BUILD, BINDINGS)

    def test_no_production_module_filters_a_profile_on_claims(self):
        builder = re.compile(r"\b(ReleaseProfile|SlotSpec)\(")
        for path in self.PRODUCTION:
            text = _source(path)
            self.assertIsNone(builder.search(text),
                              f"{path.name} constructs a profile; the whole profile is loaded and "
                              f"applicability comes from the projection")
        loader = _function_source(PROFILE, "load_profile")
        for word in ("release_claims", "selected_instruments", "policy_excluded", "claims"):
            self.assertNotIn(word, loader, f"load_profile filters steps on {word!r}")

    def test_the_runner_loads_the_profile_whole_and_reads_the_projection(self):
        text = _source(RUNNER)
        self.assertIn("load_profile(", text)
        walk = _function_source(RUNNER, "walk")
        self.assertIn("_policy_halt_command(state, binding.step_uid, context.run_dir)", walk)
        self.assertIn("not_applicable=(status == NOT_APPLICABLE)", walk)

    def test_the_facade_gate_refuses_steps_only_on_failed_and_names_not_applicable(self):
        gate = _function_source(FACADE, "_fire_sequence_gate")
        steps = gate.split('elif stage == "STEPS":', 1)[1].split('elif stage == "BUILD":', 1)[0]
        self.assertIn('if str(v) == "failed"', steps)
        self.assertNotIn('"declared"', steps, "the facade counts no unfinished steps; the receipt gate does")
        self.assertIn('if str(v) == "not_applicable"', steps)
        #: The sentence is one string literal split over two source lines.
        self.assertIn("NOT APPLICABLE under this", steps)
        self.assertIn("release's bound claim policy", steps)

    def test_the_only_filtered_profiles_are_test_helpers(self):
        for helper, name in ((TESTS_DIR / "f1_s7_cases.py", "instrument_profile"),
                             (TESTS_DIR / "f1_s5b_cases.py", "verify_profile_with_freeze")):
            self.assertIn("ReleaseProfile(", _function_source(helper, name))


class TheLocalFakeIsNamed(unittest.TestCase):
    def test_the_rehearse_command_says_what_it_is(self):
        text = _source(FACADE)
        self.assertIn("SAGA_REHEARSAL_NOTICE", text)
        self.assertIn("saga rehearsal: the fire's checkpoint progression against LOCAL FAKES", text)
        #: The notice is one string literal split over source lines.
        self.assertIn("three-agent candidate rehearsal (tropo-candidate-rehearsal.py); qualifies no", text)
        self.assertIn('print("[NOTE] " + SAGA_REHEARSAL_NOTICE)', _function_source(FACADE, "cmd_rehearse"))
        parser = text.split('sub.add_parser(\n        "rehearse"', 1)[1].split("rehearse.add_argument", 1)[0]
        self.assertIn("saga rehearsal", parser)
        self.assertIn("qualifies no instrument", parser)

    def test_the_rehearsal_gate_says_saga_rehearsal_card(self):
        gate = _function_source(FACADE, "_rehearsal_gate")
        for sentence in ("no saga rehearsal card at", "saga rehearsal card unreadable",
                         "saga rehearsal verdict is", "saga rehearsal card names version",
                         "saga rehearsal performed"):
            self.assertIn(sentence, gate)
        self.assertNotIn('"no rehearsal card at', gate)

    def saga_card(self) -> dict:
        return {"mode": "rehearsal", "verdict": "pass", "saga_id": "release:" + RUN,
                "pipeline_run_uid": RUN, "release_version": "1.97.0",
                "checkpoints_performed": 15, "schema_version": 2,
                "refusals": [], "gestures": {}, "timestamps": {}, "elapsed": {},
                "verdict_derivation": "rehearsal", "principal_gesture_rows": []}

    def test_a_saga_card_looks_fabricated_by_name(self):
        marker = rv._looks_fabricated(self.saga_card())
        self.assertTrue(marker.startswith("saga-rehearsal-card"), marker)
        self.assertIn("local fakes", marker)
        self.assertEqual(rv._looks_fabricated({"adapter": "fake", "verdict": "pass"}), "adapter='fake'")
        self.assertEqual(rv._looks_fabricated({"harness_mode": "agent", "verdict": "pass",
                                               "scenario_version": rv.SCENARIO_VERSION}), "")

    def test_a_saga_card_offered_as_harness_evidence_qualifies_nothing(self):
        receipt = {
            "receipt_kind": rv.RECEIPT_KIND, "instrument": "release-harness",
            "release_run_uid": RUN, "candidate_sha256": DIGEST, "verdict": "pass",
            "executor_or_attester": "sa.release-test-harness-001",
            "execution_mode": rv.REQUIRED_EXECUTION_MODES["release-harness"][0],
            "evidence_ref": "one-prompt-release-scorecard-rehearsal.json",
            "started_at": "2026-09-13T00:00:00Z", "completed_at": "2026-09-13T00:10:00Z",
        }
        rows = [{"event": rv.RECEIPT_KIND, "ts": "2026-09-13T00:10:00Z", "actor": "talos-t76",
                 "step": rv.INSTRUMENT_NODES["release-harness"], "data": receipt}]
        report = rv.qualification_report(
            rows, evidence_resolvers={"release-harness": lambda r: self.saga_card()})
        record = report["release-harness"]
        self.assertFalse(record.qualified, record.reason)
        self.assertIn("saga-rehearsal-card", record.reason)


if __name__ == "__main__":
    unittest.main()
