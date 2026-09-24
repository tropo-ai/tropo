#!/usr/bin/env python3
"""A KIND_TOOL binding's entry point must EXIST — f0157d692861.

    python3 -B vault/tools/tests/test_tool_entry_resolves_f0157d692861.py -v

THE GAP. `ExecutorBinding` validates that a tool binding's `entry` is non-empty
and nothing more. Its KIND_PLAYBOOK sibling
(`test_every_playbook_entry_resolves_to_something_real`) has been wired since
argus-a157 caught a binding naming the AGENT RETIREMENT playbook for a release
leaf — and non-emptiness would not have caught that either, because `e2c7d185` is
a real uid. What catches it is requiring the target to EXIST. There was no
KIND_TOOL equivalent.

WHEN IT BECOMES LOAD-BEARING. `8654900a` binds `tropo-build-release.py:main`, and
`main()` is KEEP only for the CURRENT stage of `f015578a82ba`. Its later stage
removes the symbol. On that day the registry names a callable that is not there
and nothing goes red — the registry asserting fiction, which is the
human-in-the-gap condition it was built to remove.

TWO SHAPES, AND THE TASK'S OWN METHOD NAMED ONE. The record says "split `entry`
on ':' and assert the script exists under vault/tools/". Running
`collect_from_tools()` rather than reading found FOUR tool bindings in TWO shapes,
and that method produces a FALSE RED on the fourth:

    tropo-build-release.py:main                        <script>:<callable>
    tropo-check-harness-receipt.py:main                <script>:<callable>
    tropo-publish-release.py:cmd_fire                  <script>:<callable>
    python3 .tropo/scripts/dev-pipeline/update-...py   a shell COMMAND

No colon, and under `.tropo/scripts/`. A check that reds a legitimate binding is
how a gate gets overridden into camouflage (`f01518b9a6e7`), so both shapes are
handled and NAMED rather than one being treated as malformed.

THE WIRED CONTROL lives beside this file as
`control_tool_entry_f0157d692861.py`: it mutates a real binding in a throwaway
clone, requires this suite to go RED, restores it and requires GREEN. These unit
cases prove the resolver; that fixture proves the wiring.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[3]
LIB = STUDIO_ROOT / "vault" / "tools" / "lib" / "release_bindings.py"
_spec = importlib.util.spec_from_file_location("release_bindings_under_test", LIB)
rb = importlib.util.module_from_spec(_spec)
sys.modules["release_bindings_under_test"] = rb
_spec.loader.exec_module(rb)


class TheLiveBindingsResolve(unittest.TestCase):
    """THE WIRED CHECK. This is the one that goes red on the day main() is
    deleted without its binding being edited in the same commit."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.bindings, cls.source_of = rb.collect_from_tools(STUDIO_ROOT)
        cls.tools = [b for b in cls.bindings if b.kind == rb.KIND_TOOL]

    def test_the_population_is_not_empty(self):
        # The empty-input control (f015d7e90844). A loop over nothing is green,
        # and green-over-nothing is indistinguishable from green-over-healthy —
        # which is the whole defect family this Studio pays for most.
        self.assertGreater(len(self.tools), 0,
                           "no tool bindings found: this suite would pass vacuously")

    def test_every_tool_entry_resolves_to_something_real(self):
        for binding in self.tools:
            with self.subTest(step=binding.step_uid, entry=binding.entry):
                resolved = rb.resolve_tool_entry(binding.entry, STUDIO_ROOT)
                self.assertTrue(
                    resolved.ok,
                    f"tool binding for {binding.step_uid} names {binding.entry!r}, "
                    f"which {resolved.reason}. Declared in "
                    f"{self.source_of.get(binding.step_uid)}. The binding and the "
                    f"symbol must change in the SAME commit (f0157d692861).")

    def test_both_declared_shapes_are_present_in_the_live_set(self):
        # Pins the measurement the record's method missed. If this ever fails,
        # re-read the population before trusting any entry check written from a
        # remembered list: the declaration is the list, the grep is the check.
        shapes = {rb.resolve_tool_entry(b.entry, STUDIO_ROOT).shape for b in self.tools}
        self.assertIn("script:callable", shapes)
        self.assertIn("command", shapes)


class TheScriptCallableShape(unittest.TestCase):
    """Must-catch: every way a `<script>:<callable>` entry can be a lie."""

    def test_a_missing_callable_is_caught(self):
        r = rb.resolve_tool_entry("tropo-build-release.py:no_such_callable", STUDIO_ROOT)
        self.assertFalse(r.ok)
        self.assertIn("no_such_callable", r.reason)

    def test_the_reason_says_the_callable_is_missing_not_the_script(self):
        # "bad entry" and "the script is fine, the callable is gone" are
        # different answers, and the second tells a reader what to edit.
        r = rb.resolve_tool_entry("tropo-build-release.py:no_such_callable", STUDIO_ROOT)
        self.assertIn("module-level def", r.reason)

    def test_a_missing_script_is_caught(self):
        r = rb.resolve_tool_entry("tropo-not-a-real-tool.py:main", STUDIO_ROOT)
        self.assertFalse(r.ok)
        self.assertIn("tropo-not-a-real-tool.py", r.reason)

    def test_a_colon_with_no_callable_is_caught(self):
        r = rb.resolve_tool_entry("tropo-build-release.py:", STUDIO_ROOT)
        self.assertFalse(r.ok)

    def test_the_exact_symbol_the_deletion_will_remove_resolves_today(self):
        # THE SUBJECT OF THE TASK. Green here is only meaningful beside the
        # must-catch cases above and the wired control beside this file.
        r = rb.resolve_tool_entry("tropo-build-release.py:main", STUDIO_ROOT)
        self.assertTrue(r.ok, r.reason)
        self.assertEqual(r.callable_name, "main")


class TheCommandShape(unittest.TestCase):
    """The shape the record's stated method would have false-redded."""

    LIVE = "python3 .tropo/scripts/dev-pipeline/update-subsystem-canonical-docs.py"

    def test_the_live_command_entry_resolves(self):
        r = rb.resolve_tool_entry(self.LIVE, STUDIO_ROOT)
        self.assertTrue(r.ok, r.reason)
        self.assertEqual(r.shape, "command")

    def test_a_command_naming_a_missing_script_is_caught(self):
        r = rb.resolve_tool_entry("python3 .tropo/scripts/nope.py", STUDIO_ROOT)
        self.assertFalse(r.ok)
        self.assertIn("nope.py", r.reason)

    def test_a_command_naming_no_python_file_is_caught(self):
        r = rb.resolve_tool_entry("echo hello", STUDIO_ROOT)
        self.assertFalse(r.ok)


class TheResolverDoesNotOverReach(unittest.TestCase):
    """Must-not-break: a cure that called everything broken would satisfy every
    must-catch case above and destroy the instrument (f015c84ac47e)."""

    def test_it_is_not_vacuously_false(self):
        self.assertTrue(rb.resolve_tool_entry(
            "tropo-publish-release.py:cmd_fire", STUDIO_ROOT).ok)

    def test_it_is_not_vacuously_true(self):
        self.assertFalse(rb.resolve_tool_entry(
            "tropo-publish-release.py:definitely_not_here", STUDIO_ROOT).ok)

    def test_an_empty_entry_is_refused_and_named(self):
        r = rb.resolve_tool_entry("", STUDIO_ROOT)
        self.assertFalse(r.ok)
        self.assertIn("empty", r.reason)

    def test_a_method_is_not_a_module_level_callable(self):
        # Module level only, deliberately: a runner calls the module, and a
        # method on a class inside it is not something `entry` can address.
        # `ExecutorBinding` is a class in release_bindings.py, not a def.
        r = rb.resolve_tool_entry("lib/release_bindings.py:ExecutorBinding", STUDIO_ROOT)
        self.assertFalse(r.ok)


class TheVerdictShapeIsRuled(unittest.TestCase):
    """Item 3 of the record, ruled by talos-t88 rather than defaulted.

    `collect()` does NOT raise on a dead entry. Warn-safe is the default and a
    refusal must name its irreversible harm in one sentence (deb77758); a dead
    entry point loses no data and is one line to correct. Raising in the
    collector would let one bad row take down every reader of the registry,
    including a release unrelated to it, and Mike's standing rule is that a
    machine refuses only the structurally impossible (f015cb737702).

    The gate is this suite, which goes red before anything ships.
    """

    def test_collect_does_not_raise_on_a_dead_tool_entry(self):
        rows = [{"step_uid": "8654900a", "kind": "tool",
                 "entry": "tropo-build-release.py:ghost",
                 "description": "a binding whose callable is not there"}]
        try:
            collected = rb.collect(rows)
        except rb.BindingError as exc:  # pragma: no cover - the ruling is that this does not happen
            self.fail(f"collect() refused a dead entry: {exc}. The ruling is "
                      f"warn-safe: the test is the gate, not the collector.")
        self.assertEqual(len(collected), 1)

    def test_but_the_resolver_still_calls_it_dead(self):
        # The other half: not raising must not mean not noticing.
        self.assertFalse(rb.resolve_tool_entry(
            "tropo-build-release.py:ghost", STUDIO_ROOT).ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
