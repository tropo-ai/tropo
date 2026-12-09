#!/usr/bin/env python3
"""A release page scans the working lists once, not once per item (argus-a224, 2026-12-06).

Measured on the crew Studio: `tropo-rebuild-index.py --only <list uid>`, which every
`tropo-list.py add` runs, took 102 to 115 seconds. Eight were the index. The rest was the
release-page refresh, where `work_view.release_page_model` asked `list_rows.rows_pointing_at`
about each of 173 items and each call read every file in vault/files to find the working
lists: 1.3 million file reads for one working-list row. The page now makes one scan
(`list_rows.working_wrappers`) and hands it to every call. 133 rendered pages were
byte-identical before and after.

The person-shaped mutation these tests catch: someone edits the `rows_pointing_at` call in
`release_page_model` and drops `wrappers=wrappers`, or someone changes what a handed-in scan
means so the page stops showing a row.

Fixture: the release-board refresh suite's own two-plan Studio (f015075f4be2).
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
for entry in (str(TOOLS), str(HERE)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from lib import list_rows  # noqa: E402
from lib import release_board_refresh as adapter  # noqa: E402
import test_release_board_refresh_f015075f4be2 as board  # noqa: E402

M1, M2, PLAN, PLAN2, LIST = board.M1, board.M2, board.PLAN, board.PLAN2, board.LIST


def _studio_with_a_pointing_row(base: Path):
    s = board._two_plan_studio(base)
    s.working_list([])
    s.freshen(LIST)
    data = s.root / "vault" / "lists" / f"{LIST}.jsonl"
    data.write_text(json.dumps({"item_id": "r1", "item_rank": 1, "item_status": "open",
                                "item_record": M1, "item_text": "Pick up member one"}) + "\n",
                    encoding="utf-8")
    return s


class ThePageScansTheWorkingListsOnce(unittest.TestCase):
    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="page-scan-once-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _studio_with_a_pointing_row(self._tmp)

    def test_every_item_is_asked_with_the_pages_one_scan(self):
        real_pointing, real_scan = list_rows.rows_pointing_at, list_rows._scan_working_wrappers
        asked, scans = [], []

        def pointing(root, record_uid, **kwargs):
            asked.append((record_uid, kwargs.get("wrappers")))
            return real_pointing(root, record_uid, **kwargs)

        def scan(root):
            scans.append(root)
            return real_scan(root)

        with mock.patch.object(list_rows, "rows_pointing_at", side_effect=pointing), \
                mock.patch.object(list_rows, "_scan_working_wrappers", side_effect=scan):
            result = adapter.refresh_plans(self.s.root, gesture="scan-once")

        board._planted(result.written == [PLAN, PLAN2], f"the refresh wrote {result.written}")
        board._planted({M1, M2} <= {uid for uid, _ in asked},
                       f"the page did not ask about both members of plan one: {asked}")
        self.assertEqual([uid for uid, wrappers in asked if wrappers is None], [],
                         "an item was asked without the page's scan, so it scanned the vault again")
        self.assertLessEqual(len(scans), len(result.written),
                             f"{len(scans)} scans for {len(result.written)} pages: more than one scan per page")
        self.assertLess(len(scans), len(asked),
                        "as many scans as items: the page is scanning once per item")

    def test_the_page_still_shows_the_row_that_points_at_a_member(self):
        result = adapter.refresh_plans(self.s.root, gesture="row-shown")
        rows = ((board._model(result, PLAN).get("items") or {}).get(M1, {})
                .get("next_actions") or {}).get("rows") or []
        self.assertEqual([(row["list"], row["item_id"]) for row in rows], [(LIST, "r1")])


class AHandedInScanAnswersAsAFreshOne(unittest.TestCase):
    def setUp(self):
        self._tmp = Path(tempfile.mkdtemp(prefix="page-scan-equal-")).resolve()
        self.addCleanup(shutil.rmtree, self._tmp, True)
        self.s = _studio_with_a_pointing_row(self._tmp)

    def test_same_answer_for_a_pointed_record_and_an_unpointed_one(self):
        wrappers = list_rows.working_wrappers(self.s.root)
        board._planted(any(w.get("uid") == LIST for w in wrappers), f"the scan missed the list: {wrappers}")
        pointed = list_rows.rows_pointing_at(self.s.root, M1)
        board._planted(pointed["outcome"] == "found", f"no row points at M1: {pointed}")
        for uid in (M1, M2):
            self.assertEqual(list_rows.rows_pointing_at(self.s.root, uid, wrappers=wrappers),
                             list_rows.rows_pointing_at(self.s.root, uid),
                             f"a handed-in scan answered differently for {uid}")

    def test_an_empty_handed_in_scan_is_used_and_not_replaced_by_a_fresh_one(self):
        # `wrappers=[]` is a scan that found no list. `if not wrappers` would rescan and find the row.
        self.assertEqual(list_rows.rows_pointing_at(self.s.root, M1, wrappers=[])["outcome"], "none")


if __name__ == "__main__":
    unittest.main()
