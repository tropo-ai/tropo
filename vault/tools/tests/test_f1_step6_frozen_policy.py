#!/usr/bin/env python3
"""F1 build-plan step 6 — the one recovery sentence. (It was: the freeze binds the policy.)

Design note: agents/talos/.tropo-capsule/workspace/t76/f1/step6-design.md (Talos T76,
2026-09-13).

WHAT IS LEFT, AND WHY (2026-09-20, dev-spec f015578a82ba). This module pinned the WIRING
of two tools, by reading their source: the freeze door and the walker. Both were deleted
whole with the old release path, so ten of its thirteen tests went with their subjects —
including the one asserting that three library functions are NOT declared unwired, which
stopped being true the moment their only caller was deleted (they are declared now, in
`test_every_gate_has_a_caller`, with the reason). The behavioural cases (18–23) in
f1_s6_cases drove the same door and went in the same commit.

What stays is the claim about KEPT code: the DRIFTED recovery sentence has ONE home
(`release_applicability.drift_recovery`) and the engine delegates to it.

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

ENGINE = TOOLS / "9e7003b1.py"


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


if __name__ == "__main__":
    unittest.main()
