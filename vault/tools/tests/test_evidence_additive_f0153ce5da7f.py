"""Additive reader flags for f0153ce5da7f, ruled by Argus A224 (evt 3638) with Metis G160 (evt 2618).

The defaults pinned by the locked, done spec f0150e5461af (AC2: edges up to 25 rows; AC4: read at most 65 lines and
refuse a larger count; AC5: cite emits the span's hashes and link) stay. Three flags are added and nothing else:

* ``cite <uid> <start> <end> --lines`` also prints the cited lines, through the same viewer check and the same source
  as ``read`` (a source the viewer may not read prints no line). Over 65 lines it prints the first 65 and says how many
  more the span holds, as ``read`` caps; the hashes still cover the whole span.
* ``edges <uid> --type <t>`` keeps only neighbours of that record type, before the 25-row cap.
* ``edges <uid> --json`` carries ``more``: how many visible neighbour rows the 25-row cap left out (0 when none). The
  text output is unchanged and stays silent about the cap (Argus, evt 3638 condition 3; task f01548b648a3).

Every test of a flag has a paired control: the same call without the flag prints exactly what it printed before.
The harness is the evidence route's own (tests/test_evidence_route_f0150e5461af.py); nothing there is edited.
"""
import json
import unittest

from tests import test_evidence_route_f0150e5461af as base
from tests.test_evidence_route_f0150e5461af import (
    ALICE, BOB, HUB, LINKHUB, MAX_EDGES, R1, RD1, READ_MAX, RouteCase, S01,
)


def setUpModule():
    base.setUpModule()


def tearDownModule():
    base.tearDownModule()


class CiteLines(RouteCase):
    """cite --lines: the cited lines, through read's own gate."""

    def test_the_flag_prints_the_same_numbered_lines_read_prints(self):
        s = self.s
        read = self.ok(s.evidence(ALICE, "read", RD1, "3", "5"))
        cite = s.evidence(ALICE, "cite", RD1, "3", "7", "--lines")
        body = self.ok(cite)
        self.assertEqual([(row["line"], row["text"]) for row in body["lines"]],
                         [(row["line"], row["text"]) for row in read["lines"]], cite.why())
        self.assertEqual(body["slice_sha256"], read["slice_sha256"], cite.why())
        self.assertNotIn("lines_more", body, cite.why())

    def test_control_without_the_flag_nothing_is_printed_and_nothing_changed(self):
        s = self.s
        first_line = self.ok(s.evidence(ALICE, "read", RD1, "3", "1"))["lines"][0]["text"]
        for as_json in (True, False):
            run = s.evidence(ALICE, "cite", RD1, "3", "7", as_json=as_json)
            self.assertEqual(run.code, 0, run.why())
            self.assertNotIn(first_line, run.out, run.why())
        self.assertNotIn("lines", s.evidence(ALICE, "cite", RD1, "3", "7").json)

    def test_text_mode_prints_the_lines_after_the_hashes_as_read_does(self):
        s = self.s
        run = s.evidence(ALICE, "cite", RD1, "3", "5", "--lines", as_json=False)
        self.assertEqual(run.code, 0, run.why())
        read = s.evidence(ALICE, "read", RD1, "3", "3", as_json=False)
        read_lines = [text for text in read.out.splitlines() if text[:1].isdigit() and " " in text]
        for text in read_lines:
            self.assertIn(text, run.out.splitlines(), run.why())
        self.assertIn("slice_sha256:", run.out, run.why())

    def test_a_span_over_65_lines_prints_the_first_65_says_how_many_more_and_hashes_all_of_it(self):
        s = self.s
        plain = self.ok(s.evidence(ALICE, "cite", RD1, "1", "100"))
        run = s.evidence(ALICE, "cite", RD1, "1", "100", "--lines")
        body = self.ok(run)
        self.assertEqual(len(body["lines"]), READ_MAX, run.why())
        self.assertEqual([row["line"] for row in body["lines"]], list(range(1, READ_MAX + 1)), run.why())
        self.assertEqual(body["lines_more"], 100 - READ_MAX, run.why())
        self.assertEqual(body["slice_sha256"], plain["slice_sha256"], "the hash covers the whole span " + run.why())
        text = s.evidence(ALICE, "cite", RD1, "1", "100", "--lines", as_json=False)
        self.assertIn(f"{100 - READ_MAX} more", text.out, text.why())

    def test_a_line_longer_than_the_cut_prints_cut_like_read_and_hashes_to_the_slice_hash(self):
        """RD1 line 60 holds 1,500 characters beyond the 1,400 cut. The slice hash is that of the PRINTED lines (each cut
        at 1,400) joined with newlines, so a verifier who recomputes it from what `--lines` printed must get
        `slice_sha256` (Argus's gate, a mutation that printed the line uncut survived)."""
        s = self.s
        read = self.ok(s.evidence(ALICE, "read", RD1, "58", "5"))
        body = self.ok(s.evidence(ALICE, "cite", RD1, "58", "62", "--lines"))
        printed = [(row["line"], row["text"]) for row in body["lines"]]
        self.assertEqual(printed, [(row["line"], row["text"]) for row in read["lines"]], "cite --lines and read differ")
        long_line = dict(printed)[60]
        self.assertEqual(len(long_line), base.READ_CUT, "line 60 must be printed cut at 1,400 characters")
        recomputed = base._sha("\n".join(text for _n, text in printed))
        self.assertEqual(recomputed, body["slice_sha256"], "the printed lines do not hash to the slice hash")
        text = s.evidence(ALICE, "cite", RD1, "58", "62", "--lines", as_json=False)
        self.assertIn(f"60 {long_line}", text.out.splitlines(), text.why())

    def test_a_source_the_viewer_may_not_read_prints_no_line_even_when_it_may_see_the_record(self):
        s = self.s
        # S01 is visible to BOB, but its refs name restricted R1: read, within and cite all refuse its source.
        for as_json in (True, False):
            control = s.evidence(BOB, "cite", S01, "1", "1", as_json=as_json)
            run = s.evidence(BOB, "cite", S01, "1", "1", "--lines", as_json=as_json)
            self.assertEqual(run.code, 1, run.why())
            self.assertEqual(run.identity, control.identity, "the flag changes nothing for a refused source" + run.why())
            if as_json:
                self.refused(run, "source-declined")
            self.no_restricted(run)
        outsider = s.evidence(BOB, "cite", R1, "1", "2", "--lines")
        self.refused(outsider, "not-visible")
        self.no_restricted(outsider)

    def test_the_flag_does_not_loosen_the_span_or_token_rules(self):
        s = self.s
        for args in (("0", "3"), ("5", "2"), ("1", "9999")):
            plain = s.evidence(ALICE, "cite", RD1, *args)
            flagged = s.evidence(ALICE, "cite", RD1, *args, "--lines")
            self.assertEqual(flagged.code, 1, flagged.why())
            self.refused(flagged, "bad-span")
            self.assertEqual(flagged.json.get("message"), plain.json.get("message"), flagged.why())
        token = self.ok(s.evidence(ALICE, "read", RD1, "3", "5"))["token"]
        wrong = s.evidence(ALICE, "cite", RD1, "3", "6", "--lines", "--token", token)
        self.refused(wrong, "token-mismatch")


class EdgesType(RouteCase):
    """edges --type: a filter before the cap."""

    def uncapped(self, uid: str, viewer: str, kind: str = None) -> list:
        """Visible neighbours as (relation, direction, uid), ordered, with no cap and an optional type filter."""
        visible = self.s.visible(viewer)
        types = {row["uid"]: row.get("type") for row in self.s.current_rows()}
        found = set()
        with self.s.connect() as conn:
            for src, rel, dst in conn.execute("SELECT src_uid, rel, dst_uid FROM edges WHERE src_uid=? OR dst_uid=?",
                                              (uid, uid)):
                other, direction = (dst, "out") if src == uid else (src, "in")
                if other in visible and other in types and (kind is None or types[other] == kind):
                    found.add((rel, direction, other))
        return sorted(found)

    def triples(self, run) -> list:
        return [(row.get("rel"), row.get("direction"), row.get("uid")) for row in run.rows]

    def test_a_type_keeps_only_that_type_in_the_unfiltered_order(self):
        s = self.s
        mixed = {row.get("type") for row in s.evidence(ALICE, "edges", LINKHUB).rows}
        self.assertGreaterEqual(len(mixed), 2, "the fixture hub must hold two types or this proves nothing")
        for kind in sorted(mixed):
            run = s.evidence(ALICE, "edges", LINKHUB, "--type", kind)
            self.ok(run)
            self.assertEqual(self.triples(run), self.uncapped(LINKHUB, ALICE, kind)[:MAX_EDGES], run.why())
            self.assertTrue(run.rows and all(row.get("type") == kind for row in run.rows), run.why())

    def test_the_cap_applies_after_the_filter(self):
        s = self.s
        run = s.evidence(ALICE, "edges", HUB, "--type", "note")
        self.ok(run)
        expected = self.uncapped(HUB, ALICE, "note")
        self.assertGreater(len(expected), MAX_EDGES, "the fixture hub needs more than 25 notes")
        self.assertEqual(self.triples(run), expected[:MAX_EDGES], run.why())
        self.assertEqual(run.json["more"], len(expected) - MAX_EDGES, run.why())

    def test_an_unknown_type_is_no_rows_and_not_a_refusal(self):
        for as_json in (True, False):
            run = self.s.evidence(ALICE, "edges", LINKHUB, "--type", "no-such-type", as_json=as_json)
            self.assertEqual(run.code, 0, run.why())
            if as_json:
                self.assertEqual(run.rows, [], run.why())
            else:
                self.assertIn("(no matches)", run.out, run.why())

    def test_control_without_the_flag_the_rows_are_the_pinned_ones(self):
        s = self.s
        for uid in (HUB, LINKHUB, S01):
            run = s.evidence(ALICE, "edges", uid)
            self.assertEqual(self.triples(run), self.uncapped(uid, ALICE)[:MAX_EDGES], run.why())

    def test_the_filter_never_shows_a_record_the_viewer_may_not_see(self):
        s = self.s
        for kind in ("note", "external-artifact"):
            run = s.evidence(BOB, "edges", LINKHUB, "--type", kind)
            self.assertEqual(self.triples(run), self.uncapped(LINKHUB, BOB, kind)[:MAX_EDGES], run.why())
            self.no_restricted(run)


class EdgesMore(RouteCase):
    """edges --json: how many visible rows the cap left out; the text output stays as pinned."""

    def uncapped_count(self, uid: str, viewer: str) -> int:
        return len(EdgesType.uncapped(self, uid, viewer))

    def test_json_says_how_many_rows_the_cap_left_out(self):
        s = self.s
        run = s.evidence(ALICE, "edges", HUB)
        self.ok(run)
        total = self.uncapped_count(HUB, ALICE)
        self.assertGreater(total, MAX_EDGES, "the fixture hub needs more than 25 neighbours")
        self.assertEqual(len(run.rows), MAX_EDGES, run.why())
        self.assertEqual(run.json.get("more"), total - MAX_EDGES, run.why())

    def test_json_says_zero_when_nothing_was_left_out(self):
        for uid in (S01, LINKHUB):
            run = self.s.evidence(ALICE, "edges", uid)
            self.assertEqual(run.json.get("more"), 0, run.why())

    def test_the_count_never_includes_a_row_the_viewer_may_not_see(self):
        s = self.s
        for viewer in (ALICE, BOB):
            run = s.evidence(viewer, "edges", HUB)
            expected = max(0, self.uncapped_count(HUB, viewer) - MAX_EDGES)
            self.assertEqual(run.json.get("more"), expected, run.why())
            if viewer == BOB:  # ALICE may see the restricted records; only the outsider's output must name none
                self.no_restricted(run)

    def test_control_text_mode_is_unchanged_and_stays_silent_about_the_cap(self):
        s = self.s
        run = s.evidence(ALICE, "edges", HUB, as_json=False)
        self.assertEqual(run.code, 0, run.why())
        self.assertEqual(len(run.out.splitlines()), MAX_EDGES, run.why())
        self.assertNotIn("more", run.out.lower().replace("moreover", ""), run.why())

    def test_the_type_filter_in_text_mode_is_capped_and_silent_too(self):
        again = self.s.evidence(ALICE, "edges", HUB, "--type", "note", as_json=False)
        self.assertEqual(again.code, 0, again.why())
        self.assertEqual(len(again.out.splitlines()), MAX_EDGES, again.why())
        self.assertNotIn("more", again.out.lower().replace("moreover", ""), again.why())

    def test_control_the_pinned_keys_are_still_there(self):
        body = self.s.evidence(ALICE, "edges", S01).json
        for key in ("ok", "verb", "uid", "rows"):
            self.assertIn(key, body)


if __name__ == "__main__":
    unittest.main()
