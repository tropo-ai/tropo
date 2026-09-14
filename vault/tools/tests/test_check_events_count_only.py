#!/usr/bin/env python3
"""`--count-only` looks without touching: one line, no cursor, no receipt.

talos-t69, 2026-09-11, task f01512a26aeb (metis-g130).

The SessionStart hook fetches the events, since they travel on main, and said
nothing about them. It now asks the drain tool for a count. A count that
advanced the cursor or wrote a receipt would make the next real drain report
"inbox clear" for messages nobody read; that is the failure this file exists
to keep impossible. The union is planted, never the live bus, so the test can
hold one unanswered reply_required without emitting anything real.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location(
    "tropo_check_events_count_only_under_test", TOOLS / "tropo-check-events.py"
)
assert _spec and _spec.loader
ce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ce)

PARTY = "aaaa1111"
ROOT_UID = "bbbb2222"
OTHER = "cccc3333"


def _event(uid: str, seq: int, **over) -> dict:
    base = {
        "specversion": "1.0",
        "id": f"{seq:08d}",
        "event_uid": uid,
        "type": "tropo.message.sent",
        "source": "/agents/other",
        "source_uid": OTHER,
        "time": f"2026-09-11T18:{seq:02d}:00Z",
        "lifecycle": "ephemeral",
        "subject": PARTY,
        "data": {"headline": f"message {seq}", "body": "content"},
    }
    base.update(over)
    return base


def _union() -> list[dict]:
    """Two new messages for PARTY, one of them reply_required and unanswered,
    one broadcast, and one message for somebody else."""
    rr = _event("evt_test_00000001", 1)
    rr["data"] = {"headline": "please answer", "body": "x", "reply_required": True}
    plain = _event("evt_test_00000002", 2)
    other = _event("evt_test_00000003", 3, subject=OTHER)
    bcast = _event("evt_test_00000004", 4, type="tropo.broadcast.crew", subject="")
    return [rr, plain, other, bcast]


class CountOnlyLooksWithoutTouching(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.cursor_dir = base / "cursors"
        self.receipts_dir = base / "receipts"
        self.cursor_dir.mkdir()
        self.receipts_dir.mkdir()
        self._patches = [
            patch.object(ce, "CURSOR_DIR", self.cursor_dir),
            patch.object(ce, "RECEIPTS_DIR", self.receipts_dir),
            patch.object(ce, "_load_union_read_only", _union),
            patch.object(ce.event_identity, "terminal_reply_has_renderable_content",
                         lambda *_a, **_k: True),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self.tmp.cleanup()

    def _run_count_only(self) -> str:
        out = io.StringIO()
        with redirect_stdout(out):
            code = ce.run_count_only("tester", PARTY, ROOT_UID, include_telemetry=False)
        self.assertEqual(code, 0)
        return out.getvalue()

    def test_one_line_with_both_counts(self) -> None:
        text = self._run_count_only()
        self.assertEqual(text.count("\n"), 1, text)
        self.assertEqual(text.strip(), "bus: 3 new for tester, 1 reply_required unanswered")

    def test_quiet_when_nothing_is_new_or_owed(self) -> None:
        with patch.object(ce, "_load_union_read_only", list):
            text = self._run_count_only()
        self.assertEqual(text.strip(), "bus: quiet")

    def test_writes_no_cursor_and_no_receipt(self) -> None:
        self._run_count_only()
        self.assertEqual(sorted(self.cursor_dir.iterdir()), [])
        self.assertEqual(sorted(self.receipts_dir.iterdir()), [])
        # And the next full drain still sees the same events as NEW: the
        # receipt set is empty, so the set difference is the whole union.
        new = [
            ev for ev in ce._query_new_events(None, PARTY, ROOT_UID, False, event_union=_union())
            if ce._event_key(ev) not in ce.load_receipt_set(PARTY)
        ]
        self.assertEqual(len(new), 3)

    def test_count_matches_the_real_drain_functions(self) -> None:
        """The line is derived from the same functions the full drain uses,
        not a second counter: the unanswered number equals scan_unanswered_rr."""
        unanswered = ce.scan_unanswered_rr(PARTY, ROOT_UID, event_union=_union())
        self.assertEqual(len(unanswered), 1)
        text = self._run_count_only()
        self.assertIn(f"{len(unanswered)} reply_required unanswered", text)

    def test_the_full_drain_still_persists_so_the_guarantee_is_specific(self) -> None:
        """Control: the same inputs through run_once DO write a receipt, so the
        no-write assertion above is about --count-only and not about the
        fixture being inert."""
        with patch.object(ce, "_canonical_event_union_with_projection_warning", _union), \
                redirect_stdout(io.StringIO()):
            ce.run_once("tester", PARTY, ROOT_UID, False, json_output=True)
        self.assertNotEqual(sorted(self.receipts_dir.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
