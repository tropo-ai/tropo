#!/usr/bin/env python3
"""The declared board population for f0158e31abd9 — one home, and an undeclared type RAISES.

    python3 -B vault/tools/tests/test_board_types_f0158e31abd9.py -v

WHAT IT GUARDS. `lib/work_item_types.BOARD_TYPES` and `board_types()`: the one
answer to "does this belong on an agent's work board?", consulted by both
`lib/orient_boot_current.py` and `tropo-studio-status.py`.

WHY IT EXISTS. The two boot readers each hand-wrote a WORK_TYPES tuple. They
overlapped on three types and disagreed on nine, so an agent read its packet and
then its status report and was told two different things about its own board, with
neither surface saying it answered a different question. Ruled by argus-a191
2026-09-20, who measured the counts BEFORE ruling: bug 0, idea 0, project 215,
pipeline-run 175, test-spec 90, decision 68, design-spec 33, release-plan 17,
arch-spec 12.

THE RAISE IS THE HALF THAT STOPS IT RECURRING. Both tuples this replaces were
hand-written, and a hand-written tuple that silently drops a type is how both of
these started: nothing failed, the number was just quietly wrong on a surface an
agent trusts. So a CALLER naming an undeclared type is told at the call.

AND THE RAISE IS ON THE CALLER, NEVER ON DATA. A record carrying an unclassified
`type:` is a filing question; refusing to render an agent's board over one would
be a fail-closed gate with no irreversible harm to name (deb77758). That asymmetry
is itself under test below, because getting it backwards would turn a warn into a
boot failure.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib" / "work_item_types.py"
_spec = importlib.util.spec_from_file_location("board_types_under_test", LIB)
wit = importlib.util.module_from_spec(_spec)
sys.modules["board_types_under_test"] = wit
_spec.loader.exec_module(wit)


class TheRuledSet(unittest.TestCase):
    """The eight types, and the three exclusions each with its measured reason."""

    def test_the_board_set_is_exactly_the_eight_ruled_types(self):
        self.assertEqual(wit.BOARD_TYPES, frozenset({
            'task', 'dev-spec', 'design-brief', 'design-spec',
            'test-spec', 'arch-spec', 'decision', 'release-plan'}))

    def test_project_is_not_a_board_item(self):
        # The container work belongs TO, 215 of them. Not a todo.
        self.assertNotIn('project', wit.BOARD_TYPES)
        self.assertIn('project', wit.CONTAINER_TYPES)

    def test_bug_and_idea_are_gone_entirely(self):
        # Zero records each. A filter entry that has never matched anything makes
        # a tuple look considered while doing nothing — declared and never wired,
        # inside the definition of work itself.
        for dead in ('bug', 'idea'):
            with self.subTest(type=dead):
                self.assertNotIn(dead, wit.KNOWN_BOARD_UNIVERSE)

    def test_pipeline_run_is_declared_but_not_on_the_board(self):
        # Contested (f0154c2ecc30). Counted separately and NAMED, never folded in
        # and never silently dropped — dropping it would decide a contested
        # question by omission.
        self.assertNotIn('pipeline-run', wit.BOARD_TYPES)
        self.assertIn('pipeline-run', wit.COUNTED_SEPARATELY)


class TheUndeclaredTypeRaises(unittest.TestCase):
    """argus-a191's condition, and the reason this cure is not just a third tuple."""

    def test_a_caller_naming_an_undeclared_type_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            wit.board_types(['task', 'nonsense-type'])
        self.assertIn('nonsense-type', str(caught.exception))

    def test_the_refusal_names_where_to_declare_it(self):
        with self.assertRaises(ValueError) as caught:
            wit.board_types(['not-a-type'])
        self.assertIn('work_item_types.py', str(caught.exception))

    def test_a_named_subset_of_declared_types_is_allowed(self):
        # "Two readers may differ on purpose; they may not differ by accident."
        self.assertEqual(wit.board_types(['task']), frozenset({'task'}))

    def test_a_subset_may_name_a_container_or_separate_type(self):
        # Declared, just not on the board by default — a follower legitimately
        # wants project, and says so.
        self.assertEqual(wit.board_types(['project']), frozenset({'project'}))
        self.assertEqual(wit.board_types(['pipeline-run']), frozenset({'pipeline-run'}))

    def test_no_subset_means_the_board_set(self):
        self.assertEqual(wit.board_types(), wit.BOARD_TYPES)


class TheDataPathNeverRaises(unittest.TestCase):
    """The asymmetry, under test because getting it backwards turns a warn into a
    boot failure: the RAISE is on a caller's declaration, never on record data."""

    def test_an_unclassified_record_answers_false_and_does_not_raise(self):
        self.assertFalse(wit.is_board_work({'type': 'chat-session'}))

    def test_a_record_with_no_type_answers_false(self):
        self.assertFalse(wit.is_board_work({}))

    def test_a_board_record_answers_true(self):
        self.assertTrue(wit.is_board_work({'type': 'task'}))

    def test_a_project_record_answers_false_on_the_board(self):
        self.assertFalse(wit.is_board_work({'type': 'project'}))


class TheMustNotOverReachControl(unittest.TestCase):
    """Verification item 2 of the record: the cure must not widen silently."""

    def test_no_type_outside_the_universe_is_ever_board_work(self):
        for stray in ('note', 'document', 'activation', 'pipeline', 'collection', 'agent'):
            with self.subTest(type=stray):
                self.assertFalse(wit.is_board_work({'type': stray}))

    def test_the_board_set_is_a_strict_subset_of_the_lifecycle_set(self):
        # BOARD_TYPES answers a NARROWER question than WORK_ITEM_TYPES. If it ever
        # stopped being a subset, the two sets would be answering unrelated
        # questions and the docstring would be a lie.
        self.assertTrue(wit.BOARD_TYPES < wit.WORK_ITEM_TYPES)


class TheEmptyInputControl(unittest.TestCase):
    """f015d7e90844, binding: make it green, then empty its input, and require the
    verdict to change. A predicate that answered True for everything, or for
    nothing, would pass most of the tests above."""

    def test_an_empty_named_subset_matches_nothing(self):
        self.assertEqual(wit.board_types([]), frozenset())
        self.assertFalse(wit.is_board_work({'type': 'task'}, types=[]))

    def test_the_predicate_is_not_vacuously_true(self):
        self.assertTrue(wit.is_board_work({'type': 'task'}))

    def test_the_predicate_is_not_vacuously_false(self):
        self.assertFalse(wit.is_board_work({'type': 'project'}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
