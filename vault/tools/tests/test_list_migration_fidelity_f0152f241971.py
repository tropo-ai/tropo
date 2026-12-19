#!/usr/bin/env python3
"""AC8 of f0152f241971, made runnable: the two real lists hold their sources with
ZERO FIELD LOSS, compared field by field on every row.

WHY THIS FILE EXISTS. AC8's locked command is `method: manual` and carries literal
`<build-queue-uid>` / `<metis-working-uid>` placeholders, so `tropo-verify` refuses
it ("there is nothing this tool can run") and metis-g143 ran it by hand. A criterion
a tool cannot run cannot carry a control, and a criterion with no control verifies as
`unverified` however green it is — which is what all ten of this spec's criteria
currently report. v1.100's release plan declares
`members_without_a_proven_control_max: 0`, so this is the gap, not a nicety.

THE COLLIDING STATE, in AC8's own words: *"a migration that drops unknown fields
looks complete by row count."* Every assertion below is written against that
sentence. Row counts are asserted too, but SEPARATELY and never as a proxy — the
whole point is that the count can be right while the content is not.

THE FOLD IS A RULED DEVIATION, not an accident. `working-todo.jsonl` is
append-only: 90 lines, and its own rule is "latest line per `item_id` wins". The
migration keeps the latest row per id, which folds to 46. metis-g143 verified that
number independently as non-author. Rows added with the tool AFTER migration are
not in the source and are excluded by id, never by count.

A MISSING SOURCE FAILS LOUDLY AND DOES NOT SKIP. A skip would make this suite
report "nothing to check" in exactly the voice of "everything checked" — the empty
state class (f01537fce4f1), which this release has paid for repeatedly. If the
source file is gone, that is a finding about the migration's evidence, not an
excuse to pass.

talos-t87, 2026-09-20, at metis-g143's ask on her non-author verification.
"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

#: (list uid, source path, whether the source folds append-only by latest-per-id)
BUILD_QUEUE = ("f015a8c0fecb",
               "agents/metis/.tropo-capsule/workspace/g137/v1100-build-tracker.jsonl",
               False)
METIS_TODO = ("f0150496b509",
              "agents/metis/.tropo-capsule/workspace/g137/working-todo.jsonl",
              True)


def _read_jsonl(path: Path) -> list:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is absent. AC8's evidence is the comparison against this file; "
            f"without it the criterion cannot be checked at all. That is a finding, "
            f"not a skip.")
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise AssertionError(f"{path}:{n} will not parse: {exc}") from None
    return out


def _source_items(rel: str, folds: bool) -> dict:
    """The source's items by id. Folds append-only history when the file uses it."""
    rows = _read_jsonl(REPO / rel)
    items = {}
    for row in rows:
        item_id = row.get("item_id")
        if not item_id:
            # The tracker's first line is the LIST DEFINITION (list_purpose,
            # list_fields), not an item. metis-g143's first cut counted it as a row
            # and then reported six invented missing fields; it is excluded by the
            # absence of an id, never by line number.
            continue
        if folds or item_id not in items:
            items[item_id] = row      # folds=True -> latest line per id wins
    return items


#: The lists AS THE MIGRATION LEFT THEM (3766a36bee for the build queue, 1000b9593a for
#: the working to-do), frozen beside this file. The live lists are working lists: Metis
#: re-ranks and closes rows in them every session (21a8c0ea15 dropped b9 and b10 at Mike's
#: word), so a field-by-field comparison with the live list measures her work since, not
#: the migration. The migration's fidelity is a fact about the migration commit.
FROZEN = Path(__file__).resolve().parent / "fixtures" / "list_migration_f0152f241971"


#: The fields the working lists' tools legitimately change after the migration: Metis re-ranks every session
#: (`item_rank`) and closes rows at Mike's word (`item_status`; 21a8c0ea15 dropped b9 and b10). The LIVE comparison below
#: skips exactly these and nothing else, so field loss in the live list is still seen, and the control the locked AC8 names
#: (it drops `w6.item_depends_on` from the live list) still turns the suite red. The migration's own values for these two
#: are checked against the frozen copy.
WORKING_FIELDS = ("item_rank", "item_status")


def _field_loss(src: dict, rows: dict, ignore=()) -> list:
    lost = []
    for item_id, item in sorted(src.items()):
        row = rows.get(item_id, {})
        for field, value in item.items():
            if field in ignore:
                continue
            if field not in row:
                lost.append(f"{item_id}.{field} MISSING from the list row")
            elif row[field] != value:
                lost.append(f"{item_id}.{field} differs: source={value!r} list={row[field]!r}")
    return lost


def _list_rows(uid: str, frozen: bool = False) -> dict:
    base = FROZEN if frozen else REPO / "vault" / "lists"
    rows = _read_jsonl(base / f"{uid}.jsonl")
    return {r.get("item_id"): r for r in rows if r.get("item_id")}


class BuildQueueHoldsItsSource(unittest.TestCase):
    """(a) v1.100's build queue, against Metis's tracker fixture."""

    def setUp(self):
        uid, rel, folds = BUILD_QUEUE
        self.src = _source_items(rel, folds)
        self.rows = _list_rows(uid)

    def test_every_source_item_has_a_row(self):
        missing = sorted(set(self.src) - set(self.rows))
        self.assertEqual(missing, [], f"items in the source with no list row: {missing}")

    def test_every_field_of_every_item_survives_with_its_value(self):
        """The criterion itself, against the list as the migration left it (FROZEN). Field by field, never a count and never a substring.

        A substring proxy is not hypothetical here: metis-g143's second cut compared
        against `json.dumps`, which escapes the section sign to \\u00a7, so a
        114-character string never matched its own dump and reported a loss that did
        not exist. One reader, two representations.
        """
        lost = []
        migrated = _list_rows(BUILD_QUEUE[0], frozen=True)
        for item_id, item in sorted(self.src.items()):
            row = migrated.get(item_id, {})
            for field, value in item.items():
                if field not in row:
                    lost.append(f"{item_id}.{field} MISSING from the list row")
                elif row[field] != value:
                    lost.append(f"{item_id}.{field} differs: "
                                f"source={value!r} list={row[field]!r}")
        self.assertEqual(lost, [], "\n".join(["field loss in the build queue:"] + lost))

    def test_the_live_list_loses_no_field_beyond_the_working_fields(self):
        """The live list, field by field, skipping only what people change on purpose (WORKING_FIELDS)."""
        lost = _field_loss(self.src, self.rows, ignore=WORKING_FIELDS)
        self.assertEqual(lost, [], "\n".join(["field loss in the live build queue:"] + lost))

    def test_the_count_matches_too_but_it_is_not_the_evidence(self):
        self.assertEqual(len(self.rows), len(self.src))


class MetisWorkingListHoldsItsSource(unittest.TestCase):
    """(b) Metis's working to-do, folded by latest-line-per-id, then field by field."""

    def setUp(self):
        uid, rel, folds = METIS_TODO
        self.src = _source_items(rel, folds)
        self.rows = _list_rows(uid)

    def test_the_append_only_source_folds_to_its_distinct_items(self):
        raw = len([r for r in _read_jsonl(REPO / METIS_TODO[1]) if r.get("item_id")])
        self.assertGreater(raw, len(self.src),
                           "the source is append-only, so it must hold more LINES than "
                           "distinct items; if these are equal the fold is not being "
                           "exercised and this suite proves less than it appears to")

    def test_every_folded_item_has_a_row(self):
        missing = sorted(set(self.src) - set(self.rows))
        self.assertEqual(missing, [], f"folded items with no list row: {missing}")

    def test_every_field_of_every_folded_item_survives_with_its_value(self):
        lost = []
        migrated = _list_rows(METIS_TODO[0], frozen=True)
        for item_id, item in sorted(self.src.items()):
            row = migrated.get(item_id, {})
            for field, value in item.items():
                if field not in row:
                    lost.append(f"{item_id}.{field} MISSING from the list row")
                elif row[field] != value:
                    lost.append(f"{item_id}.{field} differs: "
                                f"source={value!r} list={row[field]!r}")
        self.assertEqual(lost, [], "\n".join(["field loss in the working to-do:"] + lost))

    def test_the_live_list_loses_no_field_beyond_the_working_fields(self):
        """The live list, field by field, skipping only what people change on purpose (WORKING_FIELDS)."""
        lost = _field_loss(self.src, self.rows, ignore=WORKING_FIELDS)
        self.assertEqual(lost, [], "\n".join(["field loss in the live working to-do:"] + lost))

    def test_rows_beyond_the_source_are_tool_added_and_identified_by_id(self):
        """Excluded by ID, never by count: a row added with the tool after migration
        is not a migration failure, and a migration failure must not be able to hide
        behind one."""
        extra = sorted(set(self.rows) - set(self.src))
        for item_id in extra:
            self.assertTrue(self.rows[item_id].get("item_added_by"),
                            f"{item_id} is not in the source and names no adder")


if __name__ == "__main__":
    unittest.main()
