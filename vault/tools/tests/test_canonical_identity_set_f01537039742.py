"""`canonical_identity_set` is cheaper and refuses exactly as much — f01537039742 item 2.

The projection-completeness check compares SETS OF IDENTITIES and never reads an
event body, but it was being handed `load_event_union(...)`: 15,584 parsed dicts,
built by canonicalising every event with `json.dumps(sort_keys=True)` purely so
repeats could be compared.

The cheaper reader is only legitimate if it still REFUSES everything the union
refuses. Both of `_dedupe_event_lines`' raises require a repeated uid, so the
tests below plant exactly those repeats. **If these three refusal tests are ever
deleted or weakened, the optimisation becomes a silent removal of two integrity
checks from every emit** — which is the trade this whole task exists to refuse.

talos-t85, 2026-09-19.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

VAULT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(VAULT_ROOT / "vault" / "tools"))

from lib import event_identity  # noqa: E402


def _event(i: int, **over) -> dict:
    ev = {
        "specversion": "1.0",
        "type": "tropo.message.sent",
        "source": "/agents/test",
        "source_uid": "0123abcd",
        "time": "2026-09-19T00:00:00Z",
        "lifecycle": "evergreen",
        "id": f"e{i}",
        "event_uid": f"e{i}",
        "data": {"reply_required": False},
    }
    ev.update(over)
    return ev


def _studio(tmp: Path, events: list[dict]) -> Path:
    streams = tmp / "vault" / "events" / "streams"
    streams.mkdir(parents=True)
    (tmp / "vault" / "events" / "00-events.jsonl").write_text("", encoding="utf-8")
    (streams / "aaaa000000000001.jsonl").write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    return tmp


class CanonicalIdentitySet(unittest.TestCase):
    def test_agrees_with_the_union_exactly(self):
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), [_event(i) for i in range(40)])
            cheap = event_identity.canonical_identity_set(root)
            union = {event_identity.immutable_event_uid(e)
                     for e in event_identity.load_event_union(root)}
            self.assertEqual(cheap, union)

    def test_identical_duplicate_collapses_without_raising(self):
        """The union tolerates an exact repeat; so must this."""
        with tempfile.TemporaryDirectory() as d:
            dup = _event(1)
            root = _studio(Path(d), [_event(0), dup, dup, _event(2)])
            self.assertEqual(len(event_identity.canonical_identity_set(root)), 3)

    def test_identity_conflict_still_raises(self):
        """REFUSAL 1. Same identity, different content — must raise, as the
        union does. Without this the cheap reader is a silent removal."""
        with tempfile.TemporaryDirectory() as d:
            a = _event(1)
            b = _event(1, data={"reply_required": True})  # same uid, different body
            root = _studio(Path(d), [_event(0), a, b])
            with self.assertRaises(ValueError) as ctx:
                event_identity.canonical_identity_set(root)
            self.assertIn("event identity conflict", str(ctx.exception))
            # and the union agrees it is a conflict
            with self.assertRaises(ValueError):
                event_identity.load_event_union(root)

    def test_duplicate_release_receipt_pointer_still_raises(self):
        """REFUSAL 2. An exact repeat is fine UNLESS it carries a receipt
        pointer — that is forbidden even when the bytes match."""
        with tempfile.TemporaryDirectory() as d:
            r = _event(1, data={"receipt_sha256": "a" * 64})
            root = _studio(Path(d), [_event(0), r, r])
            with self.assertRaises(ValueError) as ctx:
                event_identity.canonical_identity_set(root)
            self.assertIn("duplicate release receipt pointer", str(ctx.exception))
            with self.assertRaises(ValueError):
                event_identity.load_event_union(root)

    def test_clean_bus_costs_zero_canonicalisations(self):
        """The whole point: a bus with no repeats must not canonicalise anything.

        Counts json.dumps calls. The union does one per event; this must do none
        until a repeat forces it. Without this assertion the function could be
        implemented identically to the union and every other test would pass.
        """
        with tempfile.TemporaryDirectory() as d:
            root = _studio(Path(d), [_event(i) for i in range(60)])
            real_dumps = event_identity.json.dumps
            calls = {"n": 0}

            def counting(*a, **k):
                calls["n"] += 1
                return real_dumps(*a, **k)

            event_identity.json.dumps = counting
            try:
                calls["n"] = 0
                event_identity.canonical_identity_set(root)
                cheap_calls = calls["n"]
                calls["n"] = 0
                event_identity.load_event_union(root)
                union_calls = calls["n"]
            finally:
                event_identity.json.dumps = real_dumps

            self.assertEqual(cheap_calls, 0, "a clean bus must cost zero canonicalisations")
            self.assertGreaterEqual(union_calls, 60, "the union should canonicalise every event")

    def test_one_repeat_costs_exactly_two_canonicalisations(self):
        """Bounded, not merely lazy: the price of a repeat is the two events
        involved, not a fallback to canonicalising the whole bus."""
        with tempfile.TemporaryDirectory() as d:
            dup = _event(5)
            root = _studio(Path(d), [_event(i) for i in range(30)] + [dup])
            real_dumps = event_identity.json.dumps
            calls = {"n": 0}

            def counting(*a, **k):
                calls["n"] += 1
                return real_dumps(*a, **k)

            event_identity.json.dumps = counting
            try:
                event_identity.canonical_identity_set(root)
            finally:
                event_identity.json.dumps = real_dumps
            self.assertEqual(calls["n"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
