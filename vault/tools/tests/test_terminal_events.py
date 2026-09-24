#!/usr/bin/env python3
"""Pin the terminal-event registry, and prove it refuses the bug that caused it.

    python3 -B vault/tools/tests/test_terminal_events.py -v

Every assertion here is per-entry on purpose. An aggregate "all terminal events
are recognised" passes when six of seven are, and a cure landing at six of seven
sites is the defect family this Studio pays for most often (f0150fa5a708,
f015aee4cdd5). Delete any single entry from TERMINAL_EVENTS and exactly one named
test below goes red, naming the entry.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS), str(TESTS.parent)]

from lib import terminal_events as TE  # noqa: E402

STUDIO_ROOT = TESTS.parent.parent.parent


class TheRegistryKnowsEachTerminalEvent(unittest.TestCase):
    """One test per entry, so a partial cure cannot pass."""

    def test_dev_close_is_terminal(self):
        self.assertTrue(TE.is_terminal("dev_closed"))

    def test_runtime_workflow_complete_is_terminal(self):
        self.assertTrue(TE.is_terminal("workflow_complete"))

    def test_doc_leg_completed_is_terminal(self):
        self.assertTrue(TE.is_terminal("doc_leg_completed"))

    def test_run_complete_is_terminal(self):
        self.assertTrue(TE.is_terminal("run_complete"))

    def test_plan_closure_is_terminal(self):
        self.assertTrue(TE.is_terminal("plan_closure"))

    def test_release_closed_is_terminal(self):
        self.assertTrue(TE.is_terminal("tropo.release.closed"))

    def test_release_completion_verified_is_terminal(self):
        self.assertTrue(TE.is_terminal("tropo.release.completion_verified"))

    def test_verdict_recorded_is_terminal(self):
        """A test-pipeline run can be two events: run_created then verdict_recorded."""
        self.assertTrue(TE.is_terminal("verdict_recorded"))

    def test_activation_superseded_is_terminal(self):
        """Ended by replacement. Over, but nothing was completed — see the pair below."""
        self.assertTrue(TE.is_terminal("activation_superseded"))

    def test_every_registered_entry_has_a_test_here(self):
        """The guard on the guards: a new entry with no per-entry test is a gap."""
        asserted = set()
        for name in dir(self):
            if not name.startswith("test_"):
                continue
            src = getattr(self, name).__func__.__code__
            asserted.update(c for c in src.co_consts if isinstance(c, str))
        missing = TE.TERMINAL_EVENTS - asserted
        self.assertEqual(missing, set(),
                         f"registered but not individually pinned: {sorted(missing)}")


class TheRegistryRefusesTheLookalikes(unittest.TestCase):
    """The four that read as terminal and are not. This is the whole point."""

    def test_package_frozen_is_not_a_close(self):
        self.assertFalse(TE.is_terminal("tropo.release.package_frozen"))
        self.assertIn("freeze", TE.why_not_terminal("tropo.release.package_frozen"))

    def test_step_completed_is_not_a_run_ending(self):
        self.assertFalse(TE.is_terminal("step_completed"))
        self.assertIsNotNone(TE.why_not_terminal("step_completed"))

    def test_stage_completed_is_not_a_run_ending(self):
        self.assertFalse(TE.is_terminal("stage_completed"))
        self.assertIsNotNone(TE.why_not_terminal("stage_completed"))

    def test_lock_repin_is_not_a_close(self):
        self.assertFalse(TE.is_terminal("dev_spec_lock_repin_finalized"))
        self.assertIsNotNone(TE.why_not_terminal("dev_spec_lock_repin_finalized"))

    def test_ended_is_not_the_same_question_as_completed(self):
        """Supersession ends a run without completing it, and both readings are needed.

        "Is this still running?" must count it; "did this complete?" must not.
        A reader with only one predicate will answer one of those questions wrongly.
        """
        self.assertTrue(TE.is_terminal("activation_superseded"))
        self.assertIn("activation_superseded", TE.ENDED_WITHOUT_COMPLETING)
        # every such event must also be terminal, or the pair is incoherent
        self.assertTrue(TE.ENDED_WITHOUT_COMPLETING <= TE.TERMINAL_EVENTS)
        # and a plain close is NOT in it — otherwise the set means nothing
        self.assertNotIn("dev_closed", TE.ENDED_WITHOUT_COMPLETING)

    def test_an_unclassified_name_is_not_a_considered_exclusion(self):
        """Unknown and deliberately-excluded must stay distinguishable.

        A reader that cannot tell "we decided this is not terminal" from "nobody
        has ever looked at this" will eventually treat the second as the first.
        """
        self.assertFalse(TE.is_terminal("some_event_nobody_has_classified"))
        self.assertIsNone(TE.why_not_terminal("some_event_nobody_has_classified"))
        self.assertIsNotNone(TE.why_not_terminal("step_completed"))


class TheHistoricalBugIsRefused(unittest.TestCase):
    """The regression control, written as the mistake actually made.

    Not the clean removal I would invent now (f0158f19fefe: an author's control
    tests the defect the author imagined). The real 2026-09-19 census knew only
    `dev_closed` and asked it of every pipeline kind. These journals are the exact
    shapes that census got wrong.
    """

    def journal(self, *event_names):
        return [{"event": n, "data": {}} for n in event_names]

    def test_a_release_run_that_closed_is_not_read_as_open(self):
        run = self.journal("step_completed", "tropo.release.package_frozen",
                           "tropo.release.closed", "status_changed")
        self.assertTrue(TE.run_reached_terminal(run))
        # and the naive test that caused the incident would have said otherwise
        self.assertNotIn("dev_closed", [e["event"] for e in run])

    def test_a_test_run_that_closed_is_not_read_as_open(self):
        run = self.journal("step_completed", "workflow_complete", "status_changed")
        self.assertTrue(TE.run_reached_terminal(run))

    def test_a_doc_run_that_closed_is_not_read_as_open(self):
        run = self.journal("step_completed", "doc_leg_completed", "status_changed")
        self.assertTrue(TE.run_reached_terminal(run))

    def test_an_app_deploy_run_that_closed_is_not_read_as_open(self):
        run = self.journal("stage_completed", "run_complete", "plan_closure")
        self.assertTrue(TE.run_reached_terminal(run))

    def test_a_genuinely_open_run_is_still_open(self):
        """The negative that makes the positives mean something."""
        run = self.journal("run_created", "step_declared", "step_started",
                           "step_completed", "verification_receipt")
        self.assertFalse(TE.run_reached_terminal(run))

    def test_a_frozen_but_unclosed_release_is_still_open(self):
        """The sharpest case: sealed, and not finished."""
        run = self.journal("step_completed", "tropo.release.package_frozen",
                           "test_aggregate")
        self.assertFalse(TE.run_reached_terminal(run))


class TheReaderHandlesRealJournalShapes(unittest.TestCase):

    def test_a_dev_close_recorded_only_as_a_receipt_kind_counts(self):
        run = [{"event": "step_completed", "data": {}},
               {"event": "some_append", "data": {"receipt_kind": "canonical-dev-close"}}]
        self.assertTrue(TE.run_reached_terminal(run))

    def test_bare_event_names_are_accepted(self):
        self.assertTrue(TE.run_reached_terminal(["step_completed", "workflow_complete"]))
        self.assertFalse(TE.run_reached_terminal(["step_completed"]))

    def test_an_empty_run_has_not_ended(self):
        self.assertFalse(TE.run_reached_terminal([]))

    def test_events_missing_data_do_not_raise(self):
        self.assertFalse(TE.run_reached_terminal([{"event": "step_completed"}]))
        self.assertTrue(TE.run_reached_terminal([{"event": "dev_closed"}]))


class TheRegistryHasNotDriftedFromTheCorpus(unittest.TestCase):
    """Does any UNREGISTERED event USUALLY end real runs? That is how a new kind arrives.

    Corpus-dependent by design, so it SKIPS on a clean clone rather than passing —
    an unobserved check must never render as a verified-clean one.

    **Why a ratio and not a count.** The first version of this check asked only
    "does this event ever end a run" and failed immediately on `run_created` (58),
    `verification_receipt` (23) and `step_completed` (8). Those are not terminal —
    they are where abandoned runs happened to stop. An abandoned run's last event is
    whatever it reached, so raw counts cannot tell a terminal event from a common
    stopping point. The signal is the *proportion of its own occurrences* that end a
    run: measured 2026-09-19, every real terminal event scored >=77.8% and every
    non-terminal <=27%, with nothing in between. This is the third instance in one
    session of an instrument that could not separate two states, and the first
    caught by a test before anything was published.

    Known limit, stated rather than hidden: an event needs >=2 run-endings before
    the ratio is asserted on, so a brand-new pipeline kind with a single run will
    not trip it (`doc_leg_completed` itself has n=1). Those are printed, not failed.
    """

    #: An event that ends its run in at least this proportion of its own
    #: occurrences is behaving like a terminal event. The measured gap is
    #: 27% -> 77.8% with nothing between, so this sits in empty space.
    ENDS_RUN_RATIO = 0.5

    def test_no_unregistered_event_ends_real_runs(self):
        runs_dir = STUDIO_ROOT / "vault" / "pipeline-runs"
        if not runs_dir.is_dir():
            self.skipTest(f"no run corpus at {runs_dir} — drift unobservable here, "
                          "which is not the same as no drift")
        journals = sorted(runs_dir.glob("*/run.jsonl"))
        if not journals:
            self.skipTest(f"no run journals under {runs_dir} — drift unobservable here")

        ends: dict[str, int] = {}
        seen: dict[str, int] = {}
        for journal in journals:
            events = []
            for line in journal.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line).get("event", ""))
                except Exception:
                    continue          # a torn line is neither presence nor absence
            for i, name in enumerate(events):
                if not name or TE.is_terminal(name) or name in TE.BOOKKEEPING_EVENTS:
                    continue
                seen[name] = seen.get(name, 0) + 1
                if all(rest in TE.BOOKKEEPING_EVENTS for rest in events[i + 1:]):
                    ends[name] = ends.get(name, 0) + 1

        behaves_terminal, singles = {}, []
        for name, n_ends in ends.items():
            ratio = n_ends / seen[name]
            if n_ends < 2:
                singles.append(f"{name} ({n_ends}/{seen[name]})")
            elif ratio >= self.ENDS_RUN_RATIO:
                behaves_terminal[name] = f"{n_ends}/{seen[name]} = {ratio:.0%}"

        if singles:
            print(f"\n  [note] ended a single run each, below the assert threshold: "
                  f"{sorted(singles)}")
        self.assertEqual(
            behaves_terminal, {},
            "these unregistered events END most of the runs they appear in, which is "
            "how a terminal event behaves — either they belong in TERMINAL_EVENTS, or "
            "in NOT_TERMINAL_LOOKALIKES with a reason: "
            f"{sorted(behaves_terminal.items())}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
