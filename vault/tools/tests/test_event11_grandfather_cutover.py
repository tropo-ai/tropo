#!/usr/bin/env python3
"""Check 11's grandfather cutover: WARN on unfixable history, ERROR on anything new.

    python3 -B vault/tools/tests/test_event11_grandfather_cutover.py -v

WHY THIS FILE EXISTS. Check `event-11` (.tropo/scripts/lib/event_validators.py)
raised a hard ERROR on every terminal reply carrying `data.message` instead of
`data.body`. The emitter has refused that shape since commit 8434c3ee6
(2026-09-18T15:40:21Z) -- the SAME commit that added the check -- so every
violation the check can still find was written before the rule, sits in an
APPEND-ONLY log, and cannot be repaired by anyone. Measured 2026-09-20: 34
distinct events, 63 error lines, all dated 2026-07 and 2026-08.

Those 63 held the substrate validator permanently RED, which made `npm test`
exit 2, which made AC5 of the landed deletion member f015578a82ba ("the studio
suite stays green") unsatisfiable as written. argus-a191 changed the severity for
pre-cutover events only. Measured: 145 failed -> 77 failed, and all 63 still
print as WARN (warnings 2317 -> 2382). Nothing is hidden.

THIS TEST IS THE CONTROL, and it is a PAIR by design (f015c84ac47e): a cure that
downgraded every violation would satisfy the must-catch half and destroy the
check. Both edges of the cutover are exercised to the second, and the
unknown-timestamp cases assert the LOUD direction -- a grandfather clause that
swallowed anything it could not date would turn one unreadable field into a
silent exemption.
"""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".tropo" / "scripts"))
sys.path.insert(0, str(ROOT / "vault" / "tools"))  # studio memory f0158f934b60

_spec = importlib.util.spec_from_file_location(
    "ev_validators_under_test", ROOT / ".tropo/scripts/lib/event_validators.py")
EV = importlib.util.module_from_spec(_spec)
sys.modules["ev_validators_under_test"] = EV
_spec.loader.exec_module(EV)

CUTOVER = "2026-09-18T15:40:21Z"  # commit 8434c3ee6: check and emitter guard, one commit


def _reply(when, uid, *, body=None, message="prose where body belongs"):
    ev = {"specversion": "1.0", "type": "tropo.message.replied",
          "source": "/agents/test", "source_uid": "34cf0f1c",
          "lifecycle": "evergreen", "id": uid, "event_uid": uid,
          "correlationid": "evt_prior", "data": {"final": True}}
    if body is not None:
        ev["data"]["body"] = body
    else:
        ev["data"]["message"] = message
    if when is not None:
        ev["time"] = when
    return ev


def severity_of_event11(ev):
    """Severity check 11 gives this event, through the REAL entry point.

    A scratch vault holding exactly one event, so the verdict cannot be borrowed
    from the studio's own log.
    """
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        d = tmp / "vault" / "events"
        d.mkdir(parents=True)
        (d / "00-events.jsonl").write_text(json.dumps(ev) + "\n", encoding="utf-8")
        findings, _, _ = EV.run_all_event_checks(tmp)
    for f in findings:
        if f.check_id == "event-11":
            return f.severity.name
    return None


class TheCutoverIsAnInstantNotADate(unittest.TestCase):
    def test_the_constant_matches_the_commit_that_added_the_guard(self):
        self.assertEqual(EV.TERMINAL_REPLY_GUARD_CUTOVER, CUTOVER)

    def test_one_second_before_the_cutover_is_grandfathered(self):
        self.assertEqual(severity_of_event11(_reply("2026-09-18T15:40:20Z", "e1")), "WARN")

    def test_one_second_after_the_cutover_is_still_an_error(self):
        self.assertEqual(severity_of_event11(_reply("2026-09-18T15:40:22Z", "e2")), "ERROR")

    def test_a_non_utc_offset_is_compared_as_an_instant_not_a_string(self):
        """2026-08-01T06:00:00-04:00 is BEFORE the cutover. A lexical compare on
        mixed offsets is wrong by up to a day, so this is its own case."""
        self.assertEqual(severity_of_event11(_reply("2026-08-01T06:00:00-04:00", "e3")), "WARN")


class RealHistoryWarnsAndNewViolationsError(unittest.TestCase):
    def test_the_measured_history_window_warns(self):
        for when in ("2026-07-15T10:00:00Z", "2026-08-30T23:59:59Z"):
            with self.subTest(when=when):
                self.assertEqual(severity_of_event11(_reply(when, "e4")), "WARN")

    def test_a_violation_emitted_today_is_an_error(self):
        self.assertEqual(severity_of_event11(_reply("2026-09-20T10:00:00Z", "e5")), "ERROR")


class TheUnknownCaseIsTheLoudOne(unittest.TestCase):
    """A grandfather clause must never exempt what it cannot date."""

    def test_a_missing_timestamp_errors(self):
        self.assertEqual(severity_of_event11(_reply(None, "e6")), "ERROR")

    def test_a_malformed_timestamp_errors(self):
        self.assertEqual(severity_of_event11(_reply("not-a-date", "e7")), "ERROR")

    def test_a_naive_timestamp_with_no_zone_errors(self):
        self.assertEqual(severity_of_event11(_reply("2026-07-15T10:00:00", "e8")), "ERROR")


class TheMustNotBreakHalf(unittest.TestCase):
    """THE HALF THAT MATTERS. A cure that downgraded everything would pass the
    tests above and leave the check unable to fail."""

    def test_a_compliant_terminal_reply_raises_nothing(self):
        self.assertIsNone(severity_of_event11(_reply("2026-09-20T10:00:00Z", "e9", body="real content")))

    def test_a_compliant_reply_before_the_cutover_also_raises_nothing(self):
        self.assertIsNone(severity_of_event11(_reply("2026-07-15T10:00:00Z", "e10", body="real content")))

    def test_the_helper_refuses_to_grandfather_a_post_cutover_event(self):
        """Direct at the predicate: the severity decision has exactly one input."""
        self.assertTrue(EV._before_terminal_reply_guard({"time": "2026-09-01T00:00:00Z"}))
        self.assertFalse(EV._before_terminal_reply_guard({"time": "2026-09-19T00:00:00Z"}))
        self.assertFalse(EV._before_terminal_reply_guard({}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
