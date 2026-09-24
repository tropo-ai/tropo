#!/usr/bin/env python3
"""f015bda876ac item 2 — "I could not look" is never a PASS.

MEASURED by argus-a189, 2026-09-20, in a git worktree with no derived index
(`vault/00-index.jsonl` ABSENT): the release gate `lock-target-release-current`
PASSED with an empty detail. On main the SAME command refuses — a member targets
a shipped release, exit 2 — and in the index-less worktree the gate found no
member rows, passed, and the command's exit moved from 2 to 3.
`test_release_gate_inputs_v192` caught the exit code. NOTHING caught the vacuous
PASS.

THE IDIOM THAT MADE IT INVISIBLE: `index = context.get("governed_index") or {}`,
then `row = index.get(uid) or {}`. An absent index becomes a dict, so every
isinstance guard is satisfied, and each later lookup returns nothing to compare
— so there is nothing to object to, so the gate passes.

Same empty-state class as item 1 (`f01537fce4f1`), from the other end of the
release: "there was nothing to check" and "I could not look" printing the same
thing.

THREE GATES HAD THE SHAPE, not one — argus-a190 asked for the sibling check
explicitly. They now share ONE refusal, because three copies of it is how two
drift back.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
PREFLIGHT = TOOLS / "tropo-release-preflight.py"

MEMBERS = ["f015aaaa0001", "f015aaaa0002"]


def _load():
    spec = importlib.util.spec_from_file_location("_preflight_under_test", PREFLIGHT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _row():
    return {"type": "dev-spec", "target_release": "1.100.0",
            "acceptance_criteria": [
                {"id": "AC1", "verify": {"method": "manual", "command": "walked at lock"}}]}


class AnUnreadableIndexIsAnERRORNeverAPass(unittest.TestCase):
    """Every gate that reads a member's row out of the governed index."""

    def setUp(self):
        self.mod = _load()
        self.gates = [
            ("lock-target-release-current", self.mod._lock_target_release_current),
            ("lock-criteria-readable", self.mod._lock_criteria_readable),
            ("lock-verify-commands-runnable", self.mod._lock_verify_commands_runnable),
        ]

    def verdict(self, fn, index):
        return fn({"fan_in_manifest": MEMBERS, "governed_index": index,
                   "version_string": "1.100.0", "shipped_tool_corpus": "."}).verdict

    def full_index(self):
        index = {uid: _row() for uid in MEMBERS}
        index["f015rel00001"] = {"type": "release", "status": "shipped",
                                 "release_version": "1.99.0"}
        return index

    def test_an_absent_index_is_an_operational_error(self):
        """The measured case: the worktree with no derived index."""
        for name, fn in self.gates:
            with self.subTest(gate=name):
                self.assertEqual(
                    self.verdict(fn, {}), self.mod.VERDICT_ERROR,
                    f"{name} PASSED with no governed index — it could not look at "
                    f"a single member and reported no objection (f015bda876ac)")

    def test_an_absent_index_says_BUILD_THE_INDEX_not_a_member_list(self):
        """TWO GUARDS, AND THIS IS WHAT MAKES EACH ONE PROVABLE.

        Caught by mutation-proving, not by writing it: disabling the
        empty-index guard left this whole class GREEN, because the per-member
        `unseen` check catches an empty index too — every member is missing from
        it. Two checks catching one defect means a mutation to either survives
        and the suite cannot say which is load-bearing (my own t44 pin).

        Both are worth keeping, because they say different things to the person
        who has to act: an empty index needs `build the index and re-run`, and a
        PARTIAL one needs the names of the members it could not see. So the
        distinct OUTPUT each produces is asserted, which is the other half of
        that pin — assert what only this check can say.
        """
        for name, fn in self.gates:
            with self.subTest(gate=name):
                detail = fn({"fan_in_manifest": MEMBERS, "governed_index": {},
                             "version_string": "1.100.0",
                             "shipped_tool_corpus": "."}).detail
                self.assertIn("index is empty", detail,
                              f"{name} fell through to the per-member refusal on an "
                              f"EMPTY index, so the empty-index guard is dead code")
                self.assertNotIn(MEMBERS[0], detail,
                                 "an empty index listed members instead of naming "
                                 "the one thing that would fix it")

    def test_a_partial_index_NAMES_the_members_it_could_not_read(self):
        """The other guard's own output, for the same reason."""
        partial = {MEMBERS[0]: _row()}
        for name, fn in self.gates:
            with self.subTest(gate=name):
                detail = fn({"fan_in_manifest": MEMBERS, "governed_index": partial,
                             "version_string": "1.100.0",
                             "shipped_tool_corpus": "."}).detail
                self.assertIn(MEMBERS[1], detail,
                              f"{name} refused a partial index without naming the "
                              f"member it could not read")

    def test_a_PARTIAL_index_is_an_operational_error_too(self):
        """The half-built case, which is the one a release actually meets.

        Without this a gate passes for exactly the members it cannot see, which
        is worse than failing outright: the members it CAN see make the run look
        like it was checked.
        """
        partial = {MEMBERS[0]: _row()}
        for name, fn in self.gates:
            with self.subTest(gate=name):
                self.assertEqual(
                    self.verdict(fn, partial), self.mod.VERDICT_ERROR,
                    f"{name} passed while {MEMBERS[1]} had no row to read")

    def test_THE_FALSE_POSITIVE_HALF_a_full_index_still_passes(self):
        """A gate that refuses everything is not a cure.

        This is the assertion that makes the two above mean something: with
        every member present and nothing wrong, all three must still PASS.
        """
        index = self.full_index()
        for name, fn in self.gates:
            with self.subTest(gate=name):
                self.assertEqual(
                    self.verdict(fn, index), self.mod.VERDICT_PASS,
                    f"{name} refused a complete, healthy index")

    def test_a_real_violation_still_fails_rather_than_erroring(self):
        """The third verdict must survive: a member targeting a SHIPPED release
        is a FAILURE, not an operational error. Collapsing "wrong" into "could
        not look" would hide the defect the gate exists to catch."""
        index = self.full_index()
        for uid in MEMBERS:
            index[uid]["target_release"] = "1.99.0"   # already shipped
        outcome = self.mod._lock_target_release_current(
            {"fan_in_manifest": MEMBERS, "governed_index": index,
             "version_string": "1.100.0"})
        self.assertNotEqual(outcome.verdict, self.mod.VERDICT_ERROR)
        self.assertNotEqual(outcome.verdict, self.mod.VERDICT_PASS,
                            "a member targeting a shipped release passed")

    def test_no_members_is_not_an_error(self):
        """Nothing to look up is genuinely nothing to judge.

        The cure must not turn an empty release into an operational error — that
        would be the same conflation pointed the other way.
        """
        for name, fn in self.gates:
            with self.subTest(gate=name):
                outcome = fn({"fan_in_manifest": [], "governed_index": {},
                              "version_string": "1.100.0", "shipped_tool_corpus": "."})
                self.assertNotEqual(
                    outcome.verdict, self.mod.VERDICT_ERROR,
                    f"{name} errored on a release with no members to check")


class ThroughTheProductionBuilderNotAHandMadeContext(unittest.TestCase):
    """argus-a190's non-author finding, and the reason my 7/7 did not see it.

    His reproduction: a throwaway worktree of origin/main with 00-index.jsonl
    and 00-index.sqlite ABSENT. `tropo-release-preflight.py --phase lock-static
    --plan-uid f015f5b02200` printed [PASS] lock-target-release-current with an
    EMPTY detail — while the same command WITH the index refuses, truthfully
    (f015053eb8c7 targets 1.97.0, already shipped). An absent index turned a
    true refusal into a pass.

    WHY THE EARLIER SUITE MISSED IT, in his words: "_index_cannot_answer never
    receives an empty index from the real builder." `release_gate_inputs
    .governed_index()` with no index file BUILDS a row per member from the
    entry, folding exactly three fields — acceptance_criteria, type, status. So
    every member has a dict row, nothing is unseen, my guard returns None, and
    the gate reads `target_release` off a row that never carried it.

    ONE LAYER UNDER THE GUARD: "the row exists" is not "the row carries the
    field this gate judges". My suite fed the helper an empty dict; the
    production door never does. That is the a2ef8240 pin — at least one test
    must call the production entry point and read the world back — and I did
    not apply it.

    So these go through `governed_index()` itself.
    """

    PLAN = "f015plan00001"
    MEMBER = "f015memb00001"

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory(prefix="gate-inputs-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / "vault" / "files" / f"{self.MEMBER}.md").write_text(
            "---\n"
            f"uid: {self.MEMBER}\n"
            "type: dev-spec\nstatus: locked\n"
            "target_release: '1.99.0'\n"
            "acceptance_criteria:\n"
            "  - id: AC1\n    behavior: x\n"
            "---\n\nbody\n", encoding="utf-8")
        self.mod = _load()
        # `lib/release_gate_inputs` uses relative imports, so it must be loaded
        # AS PART OF ITS PACKAGE rather than by bare path — loading it by path
        # raises "attempted relative import with no known parent package". The
        # point of this class is to exercise the production builder, so it is
        # imported the way production imports it.
        from lib import release_gate_inputs
        self.inputs = release_gate_inputs

    def built_index(self):
        """The REAL builder, on a studio with no 00-index.jsonl."""
        return self.inputs.governed_index(self.root, [self.MEMBER])

    def test_the_builder_folds_target_release_from_the_entry(self):
        """The field the gate judges, carried like the three beside it.

        The builder's own docstring states the rule it did not apply: "the entry
        wins because the entry is the world and the index is a projection of
        it." A fold that carries SOME of the fields the gates read is a
        projection that lies about exactly the ones it drops.
        """
        row = self.built_index()[self.MEMBER]
        self.assertEqual(row.get("target_release"), "1.99.0",
                         "the production builder still drops target_release, so "
                         "the gate judges a field that was never folded in")
        for field in ("type", "status", "acceptance_criteria"):
            self.assertIsNotNone(row.get(field), field)

    def test_the_gate_REFUSES_on_a_built_index_with_no_release_rows(self):
        """The second layer, and the one folding alone does not fix.

        `shipped` is derived from release records IN THIS INDEX. With no index
        file the builder synthesises member rows and nothing else, so there are
        no release rows, the shipped set is empty, and no member can ever match.
        The gate would pass having compared every member against nothing.
        """
        outcome = self.mod._lock_target_release_current(
            {"fan_in_manifest": [self.MEMBER],
             "governed_index": self.built_index(),
             "version_string": "1.100.0"})
        self.assertEqual(
            outcome.verdict, self.mod.VERDICT_ERROR,
            "a member declaring a target release was judged against an empty "
            "shipped set and passed — this is argus-a190's reproduction")
        self.assertIn("could not look", outcome.detail)

    def test_THE_FALSE_POSITIVE_HALF_a_real_shipped_row_still_REFUSES(self):
        """With something to compare against, the true refusal must survive.

        Verified on the primary tree too: WITH the index the real command still
        prints "[REFUSED] ... f015053eb8c7 targets 1.97.0, already shipped".
        """
        index = self.built_index()
        index["f015rel00001"] = {"uid": "f015rel00001", "type": "release",
                                 "status": "shipped", "release_version": "1.99.0"}
        outcome = self.mod._lock_target_release_current(
            {"fan_in_manifest": [self.MEMBER], "governed_index": index,
             "version_string": "1.100.0"})
        self.assertNotEqual(outcome.verdict, self.mod.VERDICT_ERROR,
                            "a complete index was reported as unreadable")
        self.assertNotEqual(outcome.verdict, self.mod.VERDICT_PASS,
                            "a member targeting a shipped release passed")
        self.assertIn(self.MEMBER, outcome.detail)

    def test_a_member_with_no_target_release_is_not_an_error(self):
        """Declaring no target release is a true answer, not a gap.

        The refusal is keyed on members that DO declare one and cannot be
        judged. Erring the other way would refuse every release whose members
        legitimately target nothing.
        """
        (self.root / "vault" / "files" / f"{self.MEMBER}.md").write_text(
            "---\n"
            f"uid: {self.MEMBER}\n"
            "type: dev-spec\nstatus: locked\n"
            "acceptance_criteria:\n  - id: AC1\n    behavior: x\n"
            "---\n\nbody\n", encoding="utf-8")
        outcome = self.mod._lock_target_release_current(
            {"fan_in_manifest": [self.MEMBER],
             "governed_index": self.built_index(),
             "version_string": "1.100.0"})
        self.assertNotEqual(outcome.verdict, self.mod.VERDICT_ERROR,
                            "a member that targets nothing was treated as "
                            "unreadable")


if __name__ == "__main__":
    unittest.main()
