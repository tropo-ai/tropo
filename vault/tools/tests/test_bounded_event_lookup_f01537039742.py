"""The terminality guard reads ONE event, not the whole bus — f01537039742 item 2.

`_is_reply_required_task` asks whether one correlation target is a
`reply_required` request. It answered by materialising and de-duplicating every
event ever written (~495 ms on a 15,556-event bus, on every reply). Its `return`
inside the loop looked like an early exit and saved nothing, because
`load_event_union` had already built the entire list before the loop began.

**These tests assert BOUNDEDNESS, not just correctness.** A correctness-only test
passes just as happily against the old whole-bus implementation, so it would prove
nothing about the change. The load-bearing assertion counts how many raw lines the
lookup consumes: finding the first event must not read the last one.

talos-t85, 2026-09-18.
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import sys

VAULT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(VAULT_ROOT / "vault" / "tools"))

from lib import event_identity  # noqa: E402


def _studio(tmp: Path, count: int) -> Path:
    """A scratch studio whose stream holds `count` events, ids e0..e{n-1}."""
    streams = tmp / "vault" / "events" / "streams"
    streams.mkdir(parents=True)
    (tmp / "vault" / "events" / "00-events.jsonl").write_text("", encoding="utf-8")
    rows = []
    for i in range(count):
        rows.append(json.dumps({
            "specversion": "1.0",
            "type": "tropo.message.sent",
            "source": "/agents/test",
            "source_uid": "0123abcd",
            "time": "2026-09-18T00:00:00Z",
            "lifecycle": "evergreen",
            "id": f"e{i}",
            "event_uid": f"e{i}",
            "data": {"reply_required": i % 2 == 0},
        }))
    (streams / "aaaa000000000001.jsonl").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return tmp


class BoundedEventLookup(unittest.TestCase):
    def test_finds_an_event_that_exists(self):
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), 50)
            found = event_identity.find_event_by_identity(root, "e7")
            self.assertIsNotNone(found)
            self.assertEqual(found["id"], "e7")

    def test_returns_none_for_an_absent_event(self):
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), 50)
            self.assertIsNone(event_identity.find_event_by_identity(root, "nope"))

    def test_stops_at_the_match_instead_of_reading_the_whole_bus(self):
        """THE assertion. Without it this file proves nothing the old code failed.

        Counts raw lines consumed. Finding the FIRST event must consume far
        fewer than finding the LAST. The old implementation consumed all of them
        for either, because the union was built before the search began.
        """
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), 500)
            real = event_identity.iter_raw_event_lines
            counter = {"n": 0}

            def counting(vault_root):
                for item in real(vault_root):
                    counter["n"] += 1
                    yield item

            event_identity.iter_raw_event_lines = counting
            try:
                counter["n"] = 0
                event_identity.find_event_by_identity(root, "e0")
                first = counter["n"]
                counter["n"] = 0
                event_identity.find_event_by_identity(root, "e499")
                last = counter["n"]
            finally:
                event_identity.iter_raw_event_lines = real

            self.assertEqual(first, 1, "finding the first event must consume exactly one line")
            self.assertEqual(last, 500, "finding the last event must consume all of them")
            self.assertLess(
                first, last / 100,
                f"lookup is not bounded: first={first} last={last} — it is reading "
                "the whole bus regardless of where the match is",
            )

    def test_absent_event_still_costs_a_full_scan(self):
        """Honest about what this does NOT fix: proving absence still reads
        everything. Named so nobody later reads boundedness as a stronger claim
        than it is — an index would fix this; streaming does not."""
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), 200)
            real = event_identity.iter_raw_event_lines
            counter = {"n": 0}

            def counting(vault_root):
                for item in real(vault_root):
                    counter["n"] += 1
                    yield item

            event_identity.iter_raw_event_lines = counting
            try:
                event_identity.find_event_by_identity(root, "absent")
            finally:
                event_identity.iter_raw_event_lines = real
            self.assertEqual(counter["n"], 200)

    def test_agrees_with_the_union_on_every_event(self):
        """The bounded reader must not answer differently from the whole-bus
        reader for anything that exists. Same source, same identity rules."""
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), 60)
            union = {e["id"]: e for e in event_identity.load_event_union(root)}
            for eid, expected in union.items():
                got = event_identity.find_event_by_identity(root, eid)
                self.assertIsNotNone(got, f"{eid} found by union but not by lookup")
                self.assertEqual(
                    got.get("data", {}).get("reply_required"),
                    expected.get("data", {}).get("reply_required"),
                    f"{eid}: bounded lookup disagrees with the union",
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
