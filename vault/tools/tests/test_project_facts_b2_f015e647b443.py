"""The golden source, Part B2 (Argus f015e647b443, rulings 4379, 4385, 4386, 4393; Metis 3183; Talos T137's brief):
`tropo-project.py facts <project> show`, the decision flag, freshness, and the work the estimate excludes.

Every case runs in the decision-list fixture's scratch Studio, files its sources through the real `bring`, reads them
through the real `tropo-evidence.py`, and records decisions through the real decisions list. A defensive comparison is
tested by standing a reader (a patched clock or projection) or a stored row (a doctored data file) in for it.

Run from vault/tools:
    env -u PYTHONPATH python3 -B -m pytest -q -p no:cacheprovider tests/test_project_facts_b2_f015e647b443.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import list_rows  # noqa: E402
import test_project_decision_list_f0152774be54 as dl  # noqa: E402
import test_project_facts_b1_f015e647b443 as b1  # noqa: E402

PROJECT, ACTOR, ACTOR_UID = dl.PROJECT, dl.ACTOR, dl.ACTOR_UID
SCRIBE = dl._Step3.SCRIBE
WHO = f"scribe ({SCRIBE})"   # the checker's name beside its id (Tiphys; Metis 3207)
QUESTION, BASIS, REVISED, VALUE, NOTE, CHANGE, REASON = (b1.QUESTION, b1.BASIS, b1.REVISED, b1.VALUE, b1.NOTE,
                                                         b1.CHANGE, b1.REASON)
LINE7 = b1.EXCERPT.splitlines()[6]
#: The line of 4321 that says what the core figure leaves out: the source-row work is still to be costed.
SCOPE_CLAIM = "Asking Talos to validate incremental cost sharing source-row work."
NO_ESTIMATE = "no estimate recorded"
SCOPE_CHANGE = "The facts page accepted in r3 has no estimate of its own yet."
FOOTER = ("Nothing here is added up: each value answers its own basis only. Work that no value counts, including a "
          "decision not yet assessed, is unknown, not zero.")
GAP = "accepted after the decision a current fact holds on, and named by no fact of this question: "
NOBODY = "checked: nobody has checked it yet"


class _B2(b1._B1):

    def pf_b2(self):
        pf = self.pf()
        self.needs(pf, "show", "render_show")
        return pf

    def show_cli(self, question, *, json_out=False, actor=ACTOR):
        return self.ok(self.s.project("facts", PROJECT, "show", "--question", question,
                                      *(["--json"] if json_out else []), actor=actor))

    def shown(self, question, viewer=ACTOR_UID, actor=None) -> dict:
        return self.pf_b2().show(self.root, PROJECT, question=question, actor=actor or viewer, viewer=viewer)

    def plain(self, question, **kw) -> str:
        return self.pf_b2().render_show(self.shown(question, **kw))

    def gap_line(self, text) -> str:
        return next((line for line in text.splitlines() if "Not yet" not in line and GAP in line), "")

    def lines_whole(self, text, *claims):
        """No claim is ever printed without its whole cited line(s): each claim line is followed by its `| ` lines,
        and a claim appears on no other line."""
        lines = text.splitlines()
        for number, line in enumerate(lines):
            if 'the claim "' in line:
                self.assertTrue(lines[number + 1].startswith("          | "), f"a claim without its line:\n{text}")
            for claim in claims:
                if claim in line:
                    self.assertTrue('the claim "' in line or line.startswith("          | "), line)

    def scope_metric(self):
        self.done("metric", "--id", "scope-work", "--question-id", "core", "--question", QUESTION, "--basis", "scope",
                  "--unit", "builder-days")

    def demonstration(self):
        """Argus's fixture (4393, renumbered): the estimate on r1, a gap r2, a scope fact 'no estimate recorded' on
        r3. The source, the decisions list."""
        source, decisions = self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", "--note", NOTE, origin="estimate")       # f1
        self.record(PROJECT, "Import the workbook cells as observations", owner=ACTOR)               # r2: a gap
        self.record(PROJECT, "Build the facts page from the same rows", owner=ACTOR)                # r3
        self.scope_metric()
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", SCOPE_CLAIM,
                  "--metric", "scope-work")                                                          # o3
        self.recorded(NO_ESTIMATE, ("o3",), "--holds-on", "r3", metric="scope-work", change=SCOPE_CHANGE)  # f2
        return source, decisions

    def doctor(self, list_uid, row_id, **fields):
        """A stored row stands in: `fields` written onto row `row_id` of a list's data file, nothing else."""
        path = self.s.data_path(list_uid) if list_uid != "facts" else self.data()
        rows = list_rows.read_rows(path, facts=list_uid == "facts")
        for row in rows:
            if row.get("item_id") == row_id:
                row.update(fields)
        list_rows.write_rows(path, rows)


class Demonstration(_B2):
    """Argus's demonstration (4385, 4386, 4393): the 4321 estimate on an accepted decision, a scope fact on another
    basis, a later decision; then a second actor's check and a revision."""

    def test_show_gives_each_basis_with_its_line_and_flags_the_gap_a_scope_fact_does_not_clear(self):
        self.demonstration()
        text = self.show_cli("WORK IS LEFT").stdout     # no id: words of the question, in another case
        lines = text.splitlines()
        self.assertEqual(lines[0], f"question id core: {QUESTION}")
        self.assertIn(f"  metric id core, basis: {BASIS}; unit: builder-days", lines)
        self.assertIn("  metric id scope-work, basis: scope; unit: builder-days", lines)
        self.assertLess(lines.index(f"  metric id core, basis: {BASIS}; unit: builder-days"), lines.index("    fact f1, current:"))
        self.assertLess(lines.index("  metric id scope-work, basis: scope; unit: builder-days"),
                        lines.index("    fact f2, current:"))
        for claim in (b1.OFFER, SCOPE_CLAIM):   # (a) each basis with its whole line beside the claim
            at = next(i for i, line in enumerate(lines) if f'the claim "{claim}"' in line)
            self.assertIn("lines 7-7", lines[at])
            self.assertIn("(current)", lines[at])
            self.assertEqual(lines[at + 1], f"          | {LINE7}")
        self.lines_whole(text, b1.OFFER, SCOPE_CLAIM)
        self.assertEqual(lines.count(f"      {NOBODY}"), 2)                                       # (b)
        self.assertIn(f"      how it is known: its author's estimate; its inputs: {NOTE}", lines)
        self.assertEqual(self.gap_line(text).strip(), (GAP + f"r2 (read them with `tropo-project.py decisions "
                                                       f"{PROJECT} show`)").strip())            # (c) and (d)
        self.assertEqual([line for line in lines if line.startswith("      value: ")],             # (e) no total
                         [f"      value: {REVISED}, for the period v1.107, as of 2026-12-21",
                          f"      value: {NO_ESTIMATE}, for the period v1.107, as of 2026-12-21"])
        self.assertEqual(lines[-1], "  " + FOOTER)                                                 # (f)
        self.assertNotIn("Import the workbook", text, "a decision's text was printed")
        result = json.loads(self.show_cli("core", json_out=True).stdout)
        self.assertEqual([b["metric_id"] for b in result["bases"]], ["core", "scope-work"])
        self.assertEqual(result["not_yet_assessed"], {"baselines": ["r1", "r3"], "unreadable": [], "rows": ["r2"]})
        self.assertEqual(result["bases"][0]["facts"][0]["support"][0]["span_text"], LINE7)

        self.ok(self.check("f1", "yes"))                         # a second actor checks the estimate
        self.assertIn(f"      checked: yes by {WHO}", self.show_cli("core").stdout.splitlines())
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", "--replaces", "f1", "--note", NOTE, origin="estimate",
                      change="The estimate was restated after its check, with the same inputs.")   # f3
        text = self.show_cli("core").stdout
        self.assertNotIn("fact f1, current:", text)
        self.assertIn("    fact f3, current:", text)
        self.assertIn("(it replaces f1)", text)
        self.assertNotIn(f"yes by {WHO}", text, "the revision inherited the check")
        self.assertEqual(self.by_fact()["f1"]["checked"], "yes", "the old check did not stay behind")
        self.assertIn(GAP + "r2 ", self.gap_line(text))


class FindingTheQuestion(_B2):

    def ready_questions(self):
        self.ready(decision=False)
        self.scope_metric()
        self.done("metric", "--id", "left", "--question", "How much budget is left?", "--basis", "pounds unspent",
                  "--unit", "GBP")
        self.recorded(VALUE, ("o1",))   # f1 on core; scope-work and left have no fact

    def test_an_id_exactly_then_words_in_any_case_and_several_matches_say_ids_and_questions_only(self):
        self.ready_questions()
        for words in ("core", "scope-work", "work is LEFT"):
            self.assertEqual(self.shown(words)["question_id"], "core", words)
        self.assertEqual(self.shown("left")["question_id"], "left", "an exact metric id did not win over the words")
        several = self.shown("is left")
        self.assertEqual(several, {"project": PROJECT, "facts_list": self.listed(), "outcome": "several questions match",
                                   "matches": [{"question_id": "core", "question": QUESTION},
                                               {"question_id": "left", "question": "How much budget is left?"}]})
        text = self.show_cli("is left").stdout
        self.assertEqual(text.splitlines(), ["several questions match; ask again with one question id:",
                                             f"  question id core: {QUESTION}", "  question id left: How much budget is left?"])
        none = self.shown("kestrel")
        self.assertEqual(none, {"project": PROJECT, "facts_list": self.listed(), "outcome": "no question matches",
                                "matches": [], "choices": several["matches"]})

    def test_the_owners_own_wording_misses_lists_every_question_picks_none_and_its_id_then_answers(self):
        """Metis 3204: two readers asked in the owner's words, were told nothing matched, and said nothing is on record.
        Argus 4406: the questions and ids, chosen by the caller, no value and no creation hint while there are any."""
        self.ready_questions()
        for words in ("How much work is left in v1.107?", "work left", "how much work remains"):
            lines = self.show_cli(words).stdout.splitlines()
            self.assertEqual(lines[1:], [f"  question id core: {QUESTION}", "  question id left: How much budget is left?"], words)
            self.assertIn("This does not mean nothing is recorded", lines[0])
            self.assertIn("ask again with its id:", lines[0])
            for absent in ("is added with", "value", VALUE, "fact f1"):
                self.assertNotIn(absent, lines[0])
        self.assertIn("    fact f1, current:", self.show_cli(lines[1].split(":")[0].split()[-1]).stdout.splitlines())

    def test_a_miss_in_a_project_with_one_question_lists_it_and_does_not_answer_it(self):
        """Metis 3212 (M1): the ordinary first project has one question, and one choice is still the caller's."""
        self.ready(decision=False)
        self.recorded(VALUE, ("o1",))
        result = self.shown("How much work is left in v1.107?")
        self.assertEqual(result, {"project": PROJECT, "facts_list": self.listed(), "outcome": "no question matches",
                                  "matches": [], "choices": [{"question_id": "core", "question": QUESTION}]})
        text = self.pf_b2().render_show(result)
        self.assertEqual(text.splitlines()[1:], [f"  question id core: {QUESTION}"])
        self.assertNotIn(VALUE, text)
        self.assertIn(f"      value: {VALUE}, for the period v1.107, as of 2026-12-21", self.plain("core").splitlines())

    def test_show_takes_the_question_bare_or_with_its_flag_and_never_both_or_neither(self):
        """Metis 3225: three of five trial agents typed `show <id>` first and got a usage error."""
        self.ready_questions()
        run = lambda *a: self.s.project("facts", PROJECT, "show", *a, actor=ACTOR)  # noqa: E731
        for asked in ("core", "spend", "work is LEFT"):   # an id, a miss, words
            for extra in ((), ("--json",)):
                self.assertEqual(self.ok(run(asked, *extra)).stdout, self.ok(run("--question", asked, *extra)).stdout)
        self.assertIn("    fact f1, current:", run("core").stdout.splitlines())
        for wrong, said in ((("core", "--question", "left"), "not allowed with argument"), ((), "is required")):
            refused = run(*wrong)
            self.assertEqual((refused.returncode, refused.stdout), (2, ""), wrong)
            self.assertIn(said, refused.stderr)

    def test_words_match_whole_words_and_a_question_id_wins_over_a_metric_id(self):
        self.ready(decision=False)   # `core` asks "How much work is left in the v1.107 core?"
        self.done("metric", "--id", "spend-gross", "--question-id", "spend", "--question", "What have we spent?",
                  "--basis", "gross", "--unit", "GBP")
        self.done("metric", "--id", "spend", "--question-id", "invoice", "--question", "What did the current invoice say?",
                  "--basis", "net", "--unit", "GBP")
        for part in ("rent", "v1.10", "wor"):   # inside current, v1.107 and work
            self.assertEqual(self.shown(part)["outcome"], "no question matches", part)
        for whole, qid in (("current", "invoice"), ("v1.107", "core"), ("CORE?", "core"), ("spend", "spend"),
                           ("spend-gross", "spend")):
            self.assertEqual(self.shown(whole).get("question_id"), qid, whole)

    def test_one_question_id_never_carries_two_wordings(self):
        """Else a value recorded for one question prints under the other's words."""
        self.ready_questions()
        before = self.rows()
        self.refused(self.facts("metric", "--id", "deposit", "--question-id", "core", "--question",
                                "How much deposit do we lose?", "--basis", "deposit", "--unit", "GBP"),
                     "question core is already asked in other words by metric core", "Nothing was written.")
        self.assertEqual(self.rows(), before)

    def test_a_metric_with_evidence_and_no_fact_says_the_evidence_waits_and_the_value_was_due(self):
        source, _ = self.ready(decision=False)
        self.done("metric", "--id", "rent", "--question", "What is the rent?", "--basis", "monthly", "--unit", "GBP",
                  "--due-date", "2000-01-01")
        self.assertIn("    its value was due 2000-01-01", self.plain("rent").splitlines())
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", SCOPE_CLAIM, "--metric", "rent",
                  "--source-date", "2000-08-01", "--source-date-basis", "stated")                                # o3
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", "No cut made.", "--metric",
                  "rent")                                                                                       # o4
        text = self.plain("rent")
        self.assertIn("    evidence for this metric awaits review: o3, source dated 2000-08-01; o4, source date unknown",
                      text.splitlines())
        self.assertNotIn(SCOPE_CLAIM, text)

    def test_show_writes_nothing(self):
        self.ready_questions()
        before = self.written()
        for words in ("core", "is left", "kestrel"):
            self.show_cli(words)
        self.assertEqual(self.written(), before)

    def test_a_project_with_no_question_says_so_and_only_then_how_one_is_added(self):
        for made in (False, True):   # no facts list at all, then a list holding an observation and no question
            if made:
                self.done("observe", "--source", self.excerpt(), "--first", "7", "--last", "7", "--claim", SCOPE_CLAIM)
            result = self.shown("core")
            self.assertEqual((result["matches"], result["choices"]), ([], []))
            self.assertEqual(self.show_cli("core").stdout.splitlines(), [
                f"project {PROJECT}'s facts list holds no question yet; nothing was computed. A question is added with "
                "`tropo-project.py facts <project> metric`."])

    def test_a_metric_with_no_fact_says_so_and_computes_nothing(self):
        self.ready_questions()
        text = self.plain("core")
        self.assertIn("    no fact is recorded for this basis yet; nothing was computed. It can be recorded with "
                      f"`tropo-project.py facts {PROJECT} record --metric scope-work`.", text)
        self.assertIn("    no decision baseline recorded for this question", text)
        lone = self.plain("left").splitlines()
        self.assertIn("    no fact is recorded for this question yet; nothing was computed. It can be recorded with "
                      f"`tropo-project.py facts {PROJECT} record --metric left`.", lone)
        self.assertFalse([line for line in lone if "value:" in line or " 0 " in line])


class WhoCheckedAndTheDecision(_B2):

    def test_a_failure_is_said_first_and_a_changed_decision_or_check_is_said(self):
        source, _ = self.ready()
        self.recorded(VALUE, ("o1",))                                                     # f1
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", origin="decision")            # f2
        self.ok(self.check("f1", "failed", "--reason", REASON))
        self.ok(self.check("f2", "yes"))
        lines = self.plain("core").splitlines()
        first = lines.index("    fact f1, current:")
        self.assertEqual(lines[first + 1], f"      checked: failed ({REASON}) by {WHO}")
        second = lines.index("    fact f2, current:")
        self.assertEqual(lines[second + 1], f"      value: {REVISED}, for the period v1.107, as of 2026-12-21")
        self.assertEqual(lines[second + 3], f"      checked: yes by {WHO}")
        self.assertIn("      holds on decision r1: accepted, and unchanged since this was recorded", lines)
        self.change_decision()
        lines = self.plain("core").splitlines()
        self.assertIn("      checked: changed since it was checked", lines)
        self.assertIn("      holds on decision r1: the decision this holds on changed after it was recorded: review it",
                      lines)
        self.edit_source(source)                    # the support goes historical and keeps its own line
        text = self.plain("core")
        self.assertIn("        o1 (historical), ", text)
        self.assertIn(f"          | {LINE7}", text)

    def test_the_checker_and_the_source_are_named_beside_their_ids_and_only_to_who_may_read_them(self):
        source, _ = self.ready(decision=False)
        self.recorded(VALUE, ("o1",))
        self.ok(self.check("f1", "yes"))
        title = self.entry(source)["title"]
        lines = self.plain("core").splitlines()
        self.assertIn(f"      checked: yes by {WHO}", lines)
        self.assertTrue([line for line in lines if line.startswith(f'        o1 (current), "{title}" ({source}) lines 7-7, ')])
        fact = self.shown("core")["bases"][0]["facts"][0]
        self.assertEqual((fact["checked_by"], fact["checked_by_name"]), (SCRIBE, "scribe"))
        self.assertEqual((fact["support"][0]["source"], fact["support"][0]["source_title"]), (source, title))
        with self.hidden_from(ACTOR_UID, SCRIBE):   # the checker's own record is not this caller's to read
            result = self.shown("core")
            self.assertIn(f"      checked: yes by {SCRIBE}", self.pf_b2().render_show(result).splitlines())
            self.assertNotIn("scribe", json.dumps(result))

    def test_every_line_of_a_longer_span_is_printed(self):
        source, _ = self.ready(decision=False)
        self.done("observe", "--source", source, "--first", "1", "--last", "7", "--claim", SCOPE_CLAIM, "--metric", "core")
        self.recorded(VALUE, ("o3",))
        lines = self.plain("core").splitlines()
        at = next(i for i, line in enumerate(lines) if SCOPE_CLAIM in line)
        self.assertEqual(lines[at + 1:at + 8], [f"          | {line}" for line in b1.EXCERPT.splitlines()[:7]])

    def test_a_note_is_printed_whatever_the_origin_and_no_note_says_nothing(self):
        self.ready(decision=False)
        self.recorded(VALUE, ("o1",), "--note", NOTE, origin="document")
        self.recorded(REVISED, ("o2",), origin="told")
        lines = self.plain("core").splitlines()
        self.assertIn(f"      how it is known: stated in a filed document; its note: {NOTE}", lines)
        self.assertIn("      how it is known: told to its author", lines)

    def test_a_viewer_who_cannot_read_the_decision_is_told_so_and_no_gap_is_claimed_cleared(self):
        _source, decisions = self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", origin="decision")
        with self.hidden_from(ACTOR_UID, decisions):
            text = self.plain("core")
        self.assertIn("      holds on decision r1: the decision this holds on cannot be read by this caller", text)
        self.assertIn("    the decision fact f1 holds on cannot be read by this caller, so what was accepted after it is "
                      "unknown", text)
        self.assertNotIn("none:", text)
        self.assertNotIn("no decision baseline recorded", text)


class Freshness(_B2):

    def test_due_after_a_date_an_event_or_no_schedule_and_out_of_date_only_with_no_newer_fact(self):
        self.ready(decision=False)
        for mid, extra in (("dated", ("--due-date", "2999-01-01")), ("event", ("--due-event", "source intake")),
                           ("open", ())):
            self.done("metric", "--id", mid, "--question-id", "core", "--question", QUESTION, "--basis", BASIS + mid,
                      "--unit", "builder-days", *extra)
            self.recorded(VALUE, ("o1",), metric=mid)          # f1 dated, f2 event, f3 open
        lines = self.plain("core").splitlines()
        self.assertIn("      freshness: next value due 2999-01-01", lines, "out of date before the date")
        self.assertIn("      freshness: next expected after source intake", lines)
        self.assertIn("      freshness: no schedule recorded", lines)
        pf = self.pf_b2()
        with mock.patch.object(pf, "_today", return_value="2999-01-01"):
            self.assertIn("      freshness: next value due 2999-01-01", self.plain("core").splitlines(), "late on the day")
        with mock.patch.object(pf, "_today", return_value="2999-01-02"):
            self.assertIn("      freshness: next value due 2999-01-01; this may be out of date: the next value was due "
                          "2999-01-01", self.plain("core").splitlines())
            self.doctor("facts", "f1", recorded_at="2999-01-01T08:00:00.000000Z")   # written on the due date
            self.assertIn("      freshness: next value due 2999-01-01; this may be out of date: the next value was due "
                          "2999-01-01", self.plain("core").splitlines(), "the write time cleared it (Argus 4399)")

    def test_only_an_evidence_date_on_or_after_the_due_date_clears_it_never_the_write_time(self):
        source, _ = self.ready(decision=False)
        self.done("metric", "--id", "dated", "--question-id", "core", "--question", QUESTION, "--basis", BASIS + " d",
                  "--unit", "builder-days", "--due-date", "2000-06-01")
        late = "      freshness: next value due 2000-06-01; this may be out of date: the next value was due 2000-06-01"
        self.lib_record(metric="dated", as_of="2000-01-01", observations=["o1"])          # f1: written today
        self.assertIn(late, self.plain("core").splitlines(), "today's write cleared it")
        self.lib_record(metric="dated", as_of="2000-01-01", observations=["o1"], replaces="f1",
                        note="the same inputs, the note edited today")                    # f2: same old support
        self.assertIn(late, self.plain("core").splitlines(), "editing the note today cleared it")
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", SCOPE_CLAIM, "--metric",
                  "dated", "--source-date", "2000-08-01", "--source-date-basis", "stated")   # o3, not yet cited
        lines = self.plain("core").splitlines()
        self.assertIn(late, lines, "evidence no fact cites cleared it")
        self.assertIn("      newer evidence for this metric awaits review: o3, source dated 2000-08-01", lines)
        self.lib_record(metric="dated", as_of="2000-01-01", observations=["o3"], replaces="f2")   # f3: a later source
        lines = self.plain("core").splitlines()
        met = "      freshness: the value due 2000-06-01 is recorded; no later due date is set"
        self.assertIn(met, lines, "a source dated after it did not clear it")
        self.assertFalse([line for line in lines if "newer evidence" in line])
        self.lib_record(metric="dated", as_of="2000-06-01", observations=["o1"], replaces="f3")   # f4: as_of alone,
        self.assertIn(met, self.plain("core").splitlines(),
                      "an as_of on the due date did not clear it")

    def test_newer_dated_evidence_awaiting_review_is_flagged_with_no_schedule_and_undated_is_not(self):
        source, _ = self.ready(decision=False)          # core has no schedule; o1 and o2 are undated
        self.recorded(VALUE, ("o1",))                    # f1, as of 2026-12-21
        for claim, date in ((SCOPE_CLAIM, "2027-01-05"), ("No cut made.", "2026-01-05"),           # o3 newer, o4 older
                            ("Continue approved independent work.", None),                         # o5 undated
                            ("Seek Mike’s choice before exceeding r5", "2026-12-21")):             # o6 the fact's date
            self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", claim, "--metric", "core",
                      *(("--source-date", date, "--source-date-basis", "stated") if date else ()))
        lines = self.plain("core").splitlines()
        self.assertIn("      freshness: no schedule recorded", lines)
        self.assertEqual([line for line in lines if "newer evidence" in line],
                         ["      newer evidence for this metric awaits review: o3, source dated 2027-01-05"])
        self.edit_source(source)                         # another line of its source changed: o3 still awaits
        self.assertIn("      newer evidence for this metric awaits review: o3, source dated 2027-01-05 (the source changed "
                      "since)", self.plain("core").splitlines())
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", SCOPE_CLAIM, "--metric", "core",
                  "--source-date", "2027-01-05", "--source-date-basis", "stated")                 # o7, as it is now
        self.recorded(REVISED, ("o7",))                  # f2 cites o7, dated as o3 is: nothing newer awaits
        lines = self.plain("core").splitlines()
        self.assertFalse([line for line in lines[lines.index("    fact f2, current:"):] if "newer evidence" in line])


class NotYetAssessed(_B2):
    """Each fact's own baseline, compared as times, accepted rows only; a time that cannot be read counts as after."""

    def gaps(self):
        return self.shown("core")["not_yet_assessed"]["rows"]

    def test_each_comparison_stood_in_for_by_a_stored_decision_row(self):
        self.ready(decision=False)
        decisions = self.decision("An early decision no fact names")                       # r1, before the baseline
        self.record(PROJECT, "The baseline the estimate holds on", owner=ACTOR)           # r2
        self.recorded(REVISED, ("o2",), "--holds-on", "r2", origin="decision")
        self.record(PROJECT, "A later decision", owner=ACTOR)                             # r3
        self.done("metric", "--id", "left", "--question", "How much budget is left?", "--basis", "pounds unspent",
                  "--unit", "GBP")
        self.recorded(VALUE, ("o1",), "--holds-on", "r3", metric="left", origin="decision")   # another question's
        self.assertEqual(self.gaps(), ["r3"], "another question's fact assessed r3 for this one")
        stamps = {r["item_id"]: r["item_accepted_at"] for r in self.s.rows(decisions)}
        self.doctor(decisions, "r1", item_accepted_at="not a time")                       # the row's time unread
        self.assertEqual(self.gaps(), ["r1", "r3"])
        self.doctor(decisions, "r1", item_accepted_at=stamps["r1"])
        self.doctor(decisions, "r2", item_accepted_at="not a time")                       # the baseline's unread
        self.assertEqual(self.gaps(), ["r1", "r3"])
        self.doctor(decisions, "r2", item_accepted_at="2000-01-01T09:00:00Z")             # times, never text
        self.doctor(decisions, "r1", item_accepted_at="2000-01-01T09:00:00.5Z")
        self.assertEqual(self.gaps(), ["r1", "r3"])
        self.doctor(decisions, "r1", item_accepted_at=stamps["r1"])
        self.doctor(decisions, "r2", item_accepted_at=stamps["r2"])
        self.doctor(decisions, "r3", item_status="declined")                              # accepted rows only
        self.assertEqual(self.gaps(), [])
        self.assertIn("    none: each decision accepted after a fact's own decision is named by a fact of this question",
                      self.plain("core"))


class WhoMayKnow(_B2):

    def test_a_denied_viewer_and_a_denied_actor_are_refused_naming_nothing(self):
        pf = self.pf_b2()
        self.demonstration()
        self.scope(PROJECT, "private")
        self.scope(str(self.listed()), "private")
        with self.as_restricted():
            for actor, viewer, words in ((self.INSIDE, self.OUTSIDE, "core"), (self.OUTSIDE, self.INSIDE, "core"),
                                         (self.INSIDE, self.OUTSIDE, "kestrel"), (self.OUTSIDE, self.INSIDE, "kestrel")):
                with self.assertRaises(pf.FactsError) as caught:   # a miss lists no question to a denied caller either
                    pf.show(self.root, PROJECT, question=words, actor=actor, viewer=viewer)
                self.assertIn("is unavailable to this caller", str(caught.exception))
                for leak in (self.OUTSIDE, self.INSIDE, QUESTION, REVISED, NO_ESTIMATE, "r2"):
                    self.assertNotIn(leak, str(caught.exception))

    def test_a_viewer_who_may_not_read_a_cited_source_gets_no_text_and_never_a_yes(self):
        source, _ = self.ready()
        self.done("metric", "--id", "dated", "--question-id", "core", "--question", QUESTION, "--basis", "by June",
                  "--unit", "builder-days", "--due-date", "2000-06-01")
        self.lib_record(metric="dated", as_of="2000-05-05", observations=["o1"])                      # f1: late
        self.assertIn("may be out of date", self.plain("core"))
        self.recorded(REVISED, ("o2",), "--note", NOTE, origin="estimate")                            # f2
        self.ok(self.check("f2", "yes"))
        self.scope(PROJECT, "ship")
        self.scope(str(self.listed()), "ship")
        self.scope(source, "ship")
        for parent in dl._members(self.entry(source).get("member_of")):
            if parent not in (PROJECT, dl.SIBLING):
                self.scope(parent, "ship")
        self.scope(source, "private")
        with self.as_restricted():
            result = self.shown("core", viewer=self.OUTSIDE)
            text = self.pf_b2().render_show(result)
        fact = result["bases"][0]["facts"][0]
        self.assertEqual(fact["support"], [{"obs_id": "o2", "source": None, "first_line": None, "last_line": None,
                                            "status": "withheld"}])
        self.assertNotEqual(fact["checked"], "yes")
        self.assertEqual([key for key in ("as_of", "origin", "author", "recorded_at", "support_fingerprint", "value")
                          if fact[key] is not None], [], "a withheld fact keeps more than its ids")
        self.assertNotIn("may be out of date", text, "a caller who cannot read the evidence was told it is late")
        self.assertEqual(text.count("      value: withheld from this caller, with its change and its check: a source it "
                                    "cites is withheld"), 2)
        self.assertNotIn("None", text)
        for line in ("        o2: withheld from this caller", "      checked: withheld from this caller"):
            self.assertIn(line, text.splitlines())
        for secret in (REVISED, NOTE, CHANGE, b1.OFFER, b1.CORE, LINE7, "yes by", "scribe", self.entry(source)["title"]):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, json.dumps(result, ensure_ascii=False))

    def test_a_stored_observation_with_no_lines_prints_no_claim(self):
        self.ready()
        self.recorded(REVISED, ("o2",))
        rows = self.rows()
        for row in rows:
            if row.get("obs_id") == "o2":
                row.pop("span_text")
        list_rows.write_rows(self.data(), rows)
        text = self.plain("core")
        self.assertIn("        o2: withheld from this caller", text.splitlines())
        self.assertNotIn(b1.OFFER, text)


if __name__ == "__main__":   # run as a script, it runs its cases rather than printing nothing (Metis 3183)
    import unittest
    unittest.main()
