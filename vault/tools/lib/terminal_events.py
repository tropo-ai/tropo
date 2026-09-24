"""One home for the question "has this pipeline run ended?".

Five pipeline kinds end with nine different event names, and four other events
carry terminal-sounding names without ending anything. Before this module every
reader hand-rolled its own list — `9e7003b1.py`, `tropo-close-dev.py`,
`tropo-lock-release-plan.py`, eight test files, and at least one census script.
A reader that knows one name silently under-reports, and the under-report looks
exactly like a run that never finished.

**That is not hypothetical.** A census written on 2026-09-19 knew only the dev
pipeline's `dev_closed` and applied it to every kind. Test, doc and release runs
were counted unclosed by construction; 27 closed runs were reported as unable to
close, and the number reached the founder and a governed record before it was
caught (`f015aee4cdd5` §Correction). This module exists so the next reader asks
the registry instead of inventing an answer.

Same shape as `relation_registry.py`, one layer over: one canonical table shared
by every reader, rather than a convention everyone is trusted to remember.

HOW THE TABLE WAS DERIVED, so it can be re-derived rather than believed
---------------------------------------------------------------------
Every candidate was classified by measurement over this Studio's 213 real run
journals, not by reading its name. The test: *does this event end its run*,
ignoring a trailing tail of `BOOKKEEPING_EVENTS`? Results, 2026-09-19:

    dev_closed                          59 occurrences   84.7% end the run
    workflow_complete                   29               82.8%
    doc_leg_completed                    1              100.0%
    run_complete                        11               90.9%
    plan_closure                         1              100.0%
    tropo.release.closed                 9               77.8%
    tropo.release.completion_verified    1              100.0%
    verdict_recorded                     2              100.0%
    activation_superseded                9              100.0%
    ---------------------------------------------------------------
    tropo.release.package_frozen        23                0.0%   a freeze, not a close
    step_completed                     561                1.4%   per step
    stage_completed                     12                0.0%   per stage
    dev_spec_lock_repin_finalized        1                0.0%   a lock repin

Every terminal event scores >=77.8%; every lookalike <=1.4%. The gap is the
evidence. `verdict_recorded` and `activation_superseded` were not in the first
draft of this table at all — the drift check in the test file found them in the
corpus, which is the check earning its place on its first run. `is_last` alone was rejected as the instrument first: `workflow_complete`
is followed by a bookkeeping `status_changed` in 29 of 29 runs and scored 0%
before that tail was discounted.

The percentages are not thresholds the code enforces — they are how the constants
below were chosen. `vault/tools/tests/test_terminal_events.py` pins the table and
carries a drift check against the live corpus.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

__all__ = [
    "TERMINAL_EVENTS",
    "NOT_TERMINAL_LOOKALIKES",
    "BOOKKEEPING_EVENTS",
    "CANONICAL_DEV_CLOSE_RECEIPT_KIND",
    "is_terminal",
    "run_reached_terminal",
    "why_not_terminal",
    "ENDED_WITHOUT_COMPLETING",
]

#: The dev close receipt's own marker. A dev run can record its close as a receipt
#: kind rather than an event name, so any honest "did it end" check must look for
#: both. Kept in step with `lib/close_receipt.CANONICAL_RECEIPT_KIND`.
CANONICAL_DEV_CLOSE_RECEIPT_KIND = "canonical-dev-close"

#: An event that ends its run. Adding a pipeline kind without adding its terminal
#: event here makes every run of that kind read as permanently open.
TERMINAL_EVENTS: frozenset[str] = frozenset({
    "dev_closed",                          # dev — the canonical dev close
    "workflow_complete",                   # dev / test / doc — runtime workflow end
    "doc_leg_completed",                   # doc
    "run_complete",                        # web / app-deploy
    "plan_closure",                        # app-deploy
    "tropo.release.closed",                # release
    "tropo.release.completion_verified",   # release
    "verdict_recorded",                    # test — a verdict-only run ends here
    "activation_superseded",               # any kind — ended by replacement, see below
})

#: Terminal, but the run ENDED WITHOUT COMPLETING its work. `activation_superseded`
#: carries `superseded_by` and a `supersession_reason` (observed: restart-from-scratch)
#: — the run stopped because another replaced it. It is over, so any "is this still
#: running?" question must count it; it finished nothing, so any "did this complete?"
#: question must not. Those are different questions and conflating them is the same
#: family of error this module exists to stop.
#:
#: Note a real ordering seen in the corpus: `dev_closed` followed by
#: `activation_superseded`. A run can close and later be superseded, so supersession
#: is not evidence the work was abandoned — only that this activation was replaced.
ENDED_WITHOUT_COMPLETING: frozenset[str] = frozenset({"activation_superseded"})

#: Events that read as terminal and are not. Registered explicitly, with the reason,
#: because the whole defect class is someone grepping for "complete" or "closed" and
#: believing the match. Consult this before adding anything to TERMINAL_EVENTS.
NOT_TERMINAL_LOOKALIKES: Mapping[str, str] = {
    "tropo.release.package_frozen":
        "a freeze, not a close — the package is sealed and the run continues; "
        "0 of 23 ended their run, and the most common next event is test_aggregate",
    "step_completed":
        "one step finished, not the run — 561 occurrences, 1.4% ended a run, "
        "and the usual next event is that step's verification_receipt",
    "stage_completed":
        "one stage finished — the usual next event is the next stage_started",
    "dev_spec_lock_repin_finalized":
        "a lock repin, not a closure; the run proceeds to verifier_findings",
}

#: Trailing bookkeeping that may legitimately follow a terminal event without
#: meaning the run continued. Used when deciding whether a terminal event ended
#: the run; never terminal on its own.
BOOKKEEPING_EVENTS: frozenset[str] = frozenset({"status_changed"})


def is_terminal(event_name: str | None) -> bool:
    """True if this event name ends a run, for any pipeline kind."""
    return bool(event_name) and event_name in TERMINAL_EVENTS


def why_not_terminal(event_name: str | None) -> str | None:
    """The registered reason a terminal-sounding event is not terminal.

    Returns None for events that are terminal, and for ones nobody has classified —
    those two are different, and the caller must not treat an unknown name as a
    considered exclusion.
    """
    return NOT_TERMINAL_LOOKALIKES.get(event_name or "")


def run_reached_terminal(events: Iterable[Mapping[str, Any] | str]) -> bool:
    """Did this run end?

    Accepts parsed journal events (dicts) or bare event names. For dicts, a dev
    close recorded only as a receipt kind counts, which is why callers should use
    this rather than testing event names themselves.

    Says nothing about *how well* the run ended: a run that closed with failing
    evidence still reached a terminal event. Acceptance is a separate question with
    a separate owner.
    """
    for event in events:
        if isinstance(event, str):
            if is_terminal(event):
                return True
            continue
        if is_terminal(event.get("event")):
            return True
        data = event.get("data") or {}
        if isinstance(data, Mapping) and data.get("receipt_kind") == CANONICAL_DEV_CLOSE_RECEIPT_KIND:
            return True
    return False
