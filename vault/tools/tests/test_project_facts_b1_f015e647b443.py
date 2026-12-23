"""The golden source, Part B1 (Argus f015e647b443; Talos T137's brief): metrics, fact revisions, independent checks and
the shared projection `facts_view`, on Part A's facts list.

Every case runs in the decision-list fixture's scratch Studio, files its sources through the real `bring`, reads them
through the real `tropo-evidence.py`, and resolves decisions through the real decisions list. A case that needs code
this build adds fails BY ASSERTION when it is absent (`needs`, or the CLI's exit 2 for an unknown verb).

Run from vault/tools:
    env -u PYTHONPATH python3 -B -m pytest -q -p no:cacheprovider tests/test_project_facts_b1_f015e647b443.py
"""
from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import list_rows  # noqa: E402
import test_project_decision_list_f0152774be54 as dl  # noqa: E402
import test_project_facts_f015e647b443 as pa  # noqa: E402

PROJECT, ACTOR, ACTOR_UID = dl.PROJECT, dl.ACTOR, dl.ACTOR_UID
CHECKER = "scribe"
#: Argus's event 4321, filed as an exact excerpt with its event id, author and time (his "Demonstration").
EXCERPT = ("# Argus to Metis, event evt_b51c083be28ac6fe_00004321\n\n"
           "From argus-a230 to metis-g166 at 2026-12-21T09:14:46Z.\n\n"
           "Size escalation to Mike for morning. Core now risks 12–14 days.\n\n"
           "Slice 3 builder report 2dee76b79b puts area 17 at 2–3 days vs my ½. Intake now 5–6 (1½ used, cells 1 plus "
           "½–1 fixes, proposals 2–3). Core 12–14 plus independent checks. Seek Mike’s choice before exceeding r5: keep "
           "full scope or defer extracted decision proposals, retaining locatable evidence and refusing unsafe "
           "proposals, for 10–11. No cut made. Asking Talos to validate incremental cost sharing source-row work. "
           "Continue approved independent work.\n")
CORE = "Core 12–14 plus independent checks"                         # line 7
OFFER = ("defer extracted decision proposals, retaining locatable evidence and refusing unsafe proposals, for "
         "10–11")                                                      # line 7, the conditional offer
QUESTION = "How much work is left in the v1.107 core?"
BASIS = "total core builder-days, build only, without independent checks"
VALUE, REVISED = "12–14 builder-days", "10–11 builder-days"
CHANGE = "The center moved from 12–14 to 10–11 builder-days because extracted proposals were deferred (r1)."
NOTE = "the conditional 10–11 offered in 4321, read as total core effort"
REASON = "the excerpt offers 10–11 only if the proposals are deferred"
#: What no command's output may carry: quotes, claims, values, the caller's words.
SECRETS = (CORE, OFFER, "12–14", "10–11", QUESTION, BASIS, CHANGE, NOTE, REASON, "kestrel", pa.CLAIM)
NO_DECISION = "is not an accepted row of this project's decisions list that this caller and every reader"


class _B1(pa._Facts):

    def setUp(self):
        super().setUp()
        self.restricted()   # adds the agent `scribe` (the independent checker) and two principals; nothing narrowed

    def needs_b1(self):
        pf = self.pf()
        self.needs(pf, "metric", "record", "check", "facts_view")
        return pf

    def quiet(self, proc):
        for secret in SECRETS:
            self.assertNotIn(secret, proc.stdout + proc.stderr)
        return proc

    def facts(self, *args, actor=ACTOR, json_out=True):
        return self.quiet(self.s.project("facts", PROJECT, *args, *(["--json"] if json_out else []), actor=actor))

    def done(self, *args, **kw) -> dict:
        return json.loads(self.ok(self.facts(*args, **kw)).stdout.strip().splitlines()[-1])

    def no(self, proc, *words):
        self.refused(proc, *words)
        self.quiet(proc)
        return proc

    def metric(self, mid="core", *extra, question=QUESTION, basis=BASIS, unit="builder-days", **kw):
        return self.facts("metric", "--id", mid, "--question", question, "--basis", basis, "--unit", unit, *extra, **kw)

    def record_args(self, value=VALUE, obs=("o1",), *extra, metric="core", origin="document", change=CHANGE):
        args = ["record", "--metric", metric, "--period", "v1.107", "--value", value, "--as-of", "2026-12-21",
                "--origin", origin, "--change", change]
        for o in obs:
            args += ["--observation", o]
        return args + list(extra)

    def fact_cmd(self, *a, actor=ACTOR, json_out=True, **kw):
        return self.facts(*self.record_args(*a, **kw), actor=actor, json_out=json_out)

    def recorded(self, *a, **kw) -> dict:
        return json.loads(self.ok(self.fact_cmd(*a, **kw)).stdout.strip().splitlines()[-1])

    def check(self, fact, outcome="yes", *extra, actor=CHECKER, json_out=True):
        return self.facts("check", "--fact", fact, "--outcome", outcome, *extra, actor=actor, json_out=json_out)

    def excerpt(self):
        return self.file("argus-4321.md", EXCERPT)

    def decision(self, text="Defer extracted decision proposals; keep locatable evidence") -> str:
        """An accepted decision r1 on the project's real decisions list; the list's uid."""
        self.record(PROJECT, text, owner=ACTOR)
        return str(self.named(PROJECT))

    def change_decision(self, row="r1"):
        """A real change to an accepted decision (tropo-list set): it stays accepted, with a new change id."""
        listed = str(self.named(PROJECT))
        before = self.change_id(row)
        self.ok(self.s.lst("set", listed, row, "--field", "item_why=reworded", "--as", ACTOR))
        self.assertNotEqual(self.change_id(row), before)

    def change_id(self, row="r1"):
        found = next(r for r in self.s.rows(str(self.named(PROJECT))) if r["item_id"] == row)
        return found["item_change_log"][-1]["change_id"]

    def ready(self, *, decision=True):
        """The demonstration's start: the excerpt filed, a metric, two observations of line 7, and r1 accepted."""
        source = self.excerpt()
        self.done("metric", "--id", "core", "--question", QUESTION, "--basis", BASIS, "--unit", "builder-days")
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", CORE, "--metric", "core")
        self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", OFFER, "--metric", "core")
        return source, (self.decision() if decision else None)

    def typed(self, kind):
        return [r for r in self.rows() if r.get("row_type") == kind]

    def view(self, viewer=ACTOR_UID):
        return self.needs_b1().facts_view(self.root, viewer, PROJECT)

    def by_fact(self, viewer=ACTOR_UID):
        return {f["fact_id"]: f for f in self.view(viewer)["facts"]}

    def edit_source(self, source):
        original = self.root / self.entry(source)["original_path"]
        original.write_text(EXCERPT.replace("Continue approved", "Carry on with approved"), encoding="utf-8")

    def lib_record(self, actor=ACTOR_UID, viewer=ACTOR_UID, **kw):
        args = dict(metric="core", period="v1.107", value=REVISED, as_of="2026-12-21", origin="estimate", change=CHANGE,
                    observations=["o2"], note=NOTE, actor=actor, viewer=viewer)
        args.update(kw)
        return self.needs_b1().record(self.root, PROJECT, **args)

    def lib_check(self, fact, outcome="yes", checker=dl._Step3.SCRIBE, **kw):
        return self.needs_b1().check(self.root, PROJECT, fact=fact, outcome=outcome, actor=checker, viewer=checker, **kw)

    def _changing(self, change):
        return pa.RetryAndRaces._changing(self, change)

    def racing(self, argvs, actor=ACTOR):
        """Each argv started while the list's own lock is held, so each plans from the same rows; then released."""
        from lib import lock_transaction
        lock = self.root / ".tropo-studio/lock-transactions" / f"list-{self.listed()}.lock"
        base = [sys.executable, "-B", str(self.s.tools / "tropo-project.py"), "--studio", str(self.root), "--as", actor,
                "facts", PROJECT]
        with lock_transaction.exclusive_workspace_lock(timeout_s=5, path=lock):
            procs = [subprocess.Popen(base + list(argv) + ["--json"], cwd=self.root, env=self.s.env(),
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for argv in argvs]
            time.sleep(10)
        outs = [p.communicate(timeout=300) for p in procs]
        return [(p.returncode, out, err) for p, (out, err) in zip(procs, outs)]

    @contextlib.contextmanager
    def killed_at_the_replace(self):
        """An in-process interruption after the lock is taken and the rows re-read, at the file's replacement."""
        with mock.patch.object(list_rows, "write_rows", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            yield


class Demonstration(_B1):
    """Argus's demonstration: the 4321 excerpt filed, observed, estimated on an accepted decision, revised, checked by
    a second actor, revised again; the old check stays behind and is not inherited."""

    def test_the_4321_estimate_recorded_revised_checked_and_revised_again(self):
        source, decisions = self.ready()
        f1 = self.recorded(VALUE, ("o1",))
        f2 = self.recorded(REVISED, ("o2",), "--holds-on", "r1", "--replaces", "f1", "--note", NOTE, origin="estimate")
        c1 = self.done("check", "--fact", "f2", "--outcome", "yes", actor=CHECKER)
        f3 = self.recorded(REVISED, ("o2",), "--holds-on", "r1", "--replaces", "f2", "--note", NOTE,
                           origin="decision", change="The estimate now holds on the accepted r1 as its decision.")
        self.assertEqual([f1["fact"], f2["fact"], c1["check"], f3["fact"]], ["f1", "f2", "c1", "f3"])
        stored = {r["fact_id"]: r for r in self.typed("fact")}
        self.assertEqual(stored["f2"]["value"], REVISED)
        self.assertEqual((stored["f2"]["holds_on_list"], stored["f2"]["holds_on"], stored["f2"]["holds_on_change"]),
                         (decisions, "r1", self.change_id()))
        self.assertEqual((stored["f2"]["change"], stored["f2"]["note"]), (CHANGE, NOTE))
        self.assertEqual(stored["f2"]["author"], ACTOR_UID)
        check = self.typed("check")[0]
        self.assertEqual((check["fact_id"], check["checker"], check["outcome"]), ("f2", dl._Step3.SCRIBE, "yes"))
        facts = self.by_fact()
        self.assertEqual({k: v["status"] for k, v in facts.items()}, {"f1": "replaced", "f2": "replaced",
                                                                       "f3": "current"})
        self.assertEqual((facts["f2"]["checked"], facts["f2"]["checked_by"]), ("yes", dl._Step3.SCRIBE),
                         "the check stays with the exact revision it judged")
        self.assertEqual((facts["f3"]["checked"], facts["f3"]["checked_by"]), ("", None), "a revision inherited it")
        self.assertEqual((facts["f3"]["question"], facts["f3"]["basis"], facts["f3"]["unit"]),
                         (QUESTION, BASIS, "builder-days"))
        self.assertEqual(facts["f3"]["support"], [{"obs_id": "o2", "source": source, "first_line": 7, "last_line": 7,
                                                    "status": "current"}])
        self.assertIs(facts["f3"]["decision_changed"], False)
        self.edit_source(source)   # the support goes historical: the old yes is no longer a yes
        facts = self.by_fact()
        self.assertEqual(facts["f2"]["checked"], "changed since it was checked")
        self.assertEqual(facts["f3"]["support"][0]["status"], "historical")

    def test_the_plain_lines_name_ids_only(self):
        """Every other case asks for --json; a person reads these."""
        source, _ = self.ready()
        lines = [self.ok(self.metric("core-2", "--due-event", "after source intake", json_out=False)).stdout,
                 self.ok(self.facts("observe", "--source", source, "--first", "7", "--last", "7", "--claim", OFFER,
                                    "--metric", "core", json_out=False)).stdout,
                 self.ok(self.fact_cmd(VALUE, ("o1",), json_out=False)).stdout,
                 self.ok(self.fact_cmd(REVISED, ("o2",), "--replaces", "f1", "--holds-on", "r1", "--note", NOTE,
                                     json_out=False)).stdout,
                 self.ok(self.check("f2", "failed", "--reason", REASON, json_out=False)).stdout]
        self.assertIn("recorded metric core-2", lines[0])
        self.assertIn("already observed o2", lines[1])
        self.assertIn("recorded fact f1 for metric core", lines[2])
        self.assertIn("recorded fact f2 for metric core, replacing f1", lines[3])
        self.assertIn("recorded check c1 of fact f2: failed", lines[4])
        for refusal in (self.fact_cmd(VALUE, (), json_out=False), self.fact_cmd(VALUE, ("o9",), json_out=False),
                        self.fact_cmd(VALUE, ("o1",), "--replaces", "f1", json_out=False),
                        self.check("f2", "yes", actor=ACTOR, json_out=False),
                        self.metric("core", basis="another basis", json_out=False)):
            self.no(refusal, "Nothing was written")


class Metrics(_B1):

    def test_a_metric_row_keeps_its_fields_and_an_unknown_schedule_stays_unknown(self):
        pf = self.needs_b1()
        first = self.done("metric", "--id", "core", "--question", QUESTION, "--basis", BASIS, "--unit", "builder-days")
        self.assertTrue(first["created_list"])
        self.done("metric", "--id", "core-checks", "--question-id", "core", "--question", QUESTION, "--basis",
                  "independent checks only", "--unit", "builder-days", "--due-date", "2026-12-31")
        self.done("metric", "--id", "intake", "--question", "When is intake done?", "--basis", "the plan", "--unit",
                  "date", "--due-event", "after source intake")
        rows = {r["metric_id"]: r for r in self.typed("metric")}
        self.assertEqual((rows["core"]["question_id"], rows["core"]["due_date"], rows["core"]["due_event"]),
                         ("core", None, None), "no schedule given must stay unknown, never guessed")
        self.assertEqual((rows["core-checks"]["question_id"], rows["core-checks"]["due_date"]), ("core", "2026-12-31"))
        self.assertEqual(rows["intake"]["due_event"], "after source intake")
        self.assertEqual((rows["core"]["question"], rows["core"]["basis"], rows["core"]["unit"]),
                         (QUESTION, BASIS, "builder-days"))
        self.assertEqual(rows["core"]["author"], ACTOR_UID)
        self.assertRegex(rows["core"]["recorded_at"], dl.STAMP)
        self.assertEqual(sorted(m["metric_id"] for m in pf.facts_view(self.root, ACTOR_UID, PROJECT)["metrics"]),
                         ["core", "core-checks", "intake"])

    def test_a_metric_is_never_edited_and_a_repeat_writes_nothing(self):
        self.ok(self.metric("core"))
        stored = self.data().read_bytes()
        again = self.done("metric", "--id", "core", "--question", QUESTION, "--basis", BASIS, "--unit", "builder-days")
        self.assertEqual(again["outcome"], "already recorded")
        self.no(self.metric("core", basis="build and checks"), "metric core already exists", "never edited")
        self.no(self.metric("core", "--due-date", "2026-12-31"), "metric core already exists")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_metric_arguments_are_refused_before_anything_is_written(self):
        before = self.written()
        for extra, words in ((("--due-date", "2026-12-31", "--due-event", "after intake"), "not both"),
                             (("--due-date", "31 Dec"), "YYYY-MM-DD"), (("--due-date", "2026-02-30"), "YYYY-MM-DD"),
                             (("--question-id", "a b"), "plain id")):
            self.no(self.metric("core", *extra), words, "Nothing was written")
        self.no(self.metric("not an id"), "plain id")
        self.no(self.metric("core", basis=" "), "metric needs --basis")
        self.assertEqual(self.written(), before)

    def test_a_reused_request_id_with_other_asking_is_refused(self):
        self.ok(self.metric("core", "--request-id", "m-1"))
        stored = self.data().read_bytes()
        self.no(self.metric("other", "--request-id", "m-1"), "request m-1 already recorded metric core",
                "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_two_metric_writers_racing_both_land(self):
        self.needs_b1().ensure_facts_list(self.root, PROJECT, author=ACTOR, viewer=ACTOR_UID)
        outs = self.racing([("metric", "--id", mid, "--question", QUESTION, "--basis", BASIS, "--unit", "d")
                            for mid in ("a", "b")])
        self.assertEqual([code for code, _o, _e in outs], [0, 0], outs)
        self.assertEqual(sorted(r["metric_id"] for r in self.typed("metric")), ["a", "b"])
        self.assertEqual(sorted(r["item_id"] for r in self.typed("metric")), ["m1", "m2"])

    def test_a_kill_at_the_replace_leaves_the_file_whole_and_a_retry_lands_once(self):
        pf = self.needs_b1()
        pf.ensure_facts_list(self.root, PROJECT, author=ACTOR, viewer=ACTOR_UID)
        args = dict(metric_id="core", question=QUESTION, basis=BASIS, unit="d", actor=ACTOR_UID, viewer=ACTOR_UID)
        with self.killed_at_the_replace():
            pf.metric(self.root, PROJECT, **args)
        self.assertEqual(self.rows(), [])
        self.assertEqual(pf.metric(self.root, PROJECT, **args)["outcome"], "recorded")
        self.assertEqual(pf.metric(self.root, PROJECT, **args)["outcome"], "already recorded")
        self.assertEqual(len(self.rows()), 1)


class ObserveWithAMetric(_B1):

    def test_an_unknown_metric_is_refused_before_the_source_is_read(self):
        pf = self.needs_b1()
        source = self.excerpt()
        self.ok(self.metric("core"))
        stored = self.data().read_bytes()
        with mock.patch.object(pf, "_span", side_effect=AssertionError("the source was read")), \
                mock.patch.object(pf, "_reader", side_effect=AssertionError("the reader was run")), \
                self.assertRaises(pf.FactsError) as caught:
            self.call(source, 7, 7, CORE, metric="nope")
        self.assertIn("metric nope is not a metric of this project's facts list", str(caught.exception))
        self.no(self.facts("observe", "--source", source, "--first", "7", "--last", "7", "--claim", CORE, "--metric",
                           "nope"), "metric nope is not a metric")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_the_metric_is_stored_and_is_part_of_the_retry_key(self):
        source = self.excerpt()
        self.ok(self.metric("core"))
        self.ok(self.metric("checks"))
        plain = self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", CORE)
        with_core = self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", CORE,
                              "--metric", "core")
        with_checks = self.done("observe", "--source", source, "--first", "7", "--last", "7", "--claim", CORE,
                                "--metric", "checks")
        self.assertEqual([plain["observation"], with_core["observation"], with_checks["observation"]],
                         ["o1", "o2", "o3"], "the same line under another metric was taken as already observed")
        self.assertEqual([r.get("metric_id") for r in self.typed("observation")], [None, "core", "checks"])
        stored = self.data().read_bytes()
        self.no(self.facts("observe", "--source", source, "--first", "7", "--last", "7", "--claim", CORE,
                           "--request-id", with_core["request_id"]), "other lines, claim, date or metric")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_CONTROL_an_observation_with_no_metric_keeps_its_part_a_retry_id(self):
        """Rows written by Part A hold no metric; their automatic request id must not move, or a retry of one would
        write a second row. Part A's key, computed here as Part A computed it."""
        import hashlib
        source = self.note()
        first = self.observed(source, 3, 3, pa.CLAIM)
        row = self.rows()[0]
        part_a = "auto-" + hashlib.sha256(json.dumps(
            [PROJECT, source, 3, 3, row["source_hash"], row["extraction_hash"], row["slice_sha256"],
             pa.CLAIM]).encode()).hexdigest()[:16]
        self.assertEqual(first["request_id"], part_a)
        self.assertEqual(self.observed(source, 3, 3, pa.CLAIM)["observation"], first["observation"])


class Record(_B1):

    def test_a_missing_citation_is_refused_before_any_row_is_saved(self):
        self.ready()
        stored = self.data().read_bytes()
        self.no(self.fact_cmd(VALUE, ()), "record needs --observation", "Nothing was written")
        self.no(self.fact_cmd(VALUE, ("o1",), change=" "), "record needs --change", "Nothing was written")
        self.no(self.fact_cmd(VALUE, ("o1",), change="It moved. Then it moved back."), "one plain sentence")
        self.no(self.fact_cmd(VALUE, ("o1",), origin="decision"), "--origin decision needs --holds-on")
        self.no(self.fact_cmd(VALUE, ("o1",), origin="guess"), "--origin is decision, document, told or estimate")
        self.no(self.fact_cmd(VALUE, ("o1",), metric="nope"), "metric nope is not a metric")
        self.no(self.facts(*[a if a != "2026-12-21" else "21 Dec" for a in self.record_args(VALUE, ("o1",))]),
                "--as-of takes a date")
        self.assertEqual(self.data().read_bytes(), stored)
        self.assertEqual(self.typed("fact"), [])

    def test_a_project_with_no_facts_list_takes_no_fact(self):
        self.needs_b1()
        before = self.written()
        self.no(self.fact_cmd(VALUE, ("o1",)), "has no facts list yet", "Nothing was written")
        self.assertEqual(self.written(), before)

    def test_the_value_is_kept_exactly_and_the_dates_apart(self):
        self.ready()
        self.recorded("  10–11 builder-days ", ("o2",))
        fact = self.typed("fact")[0]
        self.assertEqual(fact["value"], "  10–11 builder-days ")
        self.assertEqual(fact["as_of"], "2026-12-21")
        self.assertRegex(fact["recorded_at"], dl.STAMP)
        self.assertEqual(fact["observations"], ["o2"])

    def test_an_unknown_a_historical_and_a_withheld_observation_are_refused_alike(self):
        source, _ = self.ready()
        other = self.file("other.md", "# Other\n\nThe gate is green.\n")
        self.done("observe", "--source", other, "--first", "3", "--last", "3", "--claim", "green")   # o3
        stored = self.data().read_bytes()
        self.no(self.fact_cmd(VALUE, ("o9",)), "observation o9 is not a current observation", "Nothing was written")
        with self.hidden_from(ACTOR_UID, other):
            with self.assertRaises(self.pf().FactsError) as caught:
                self.lib_record(observations=["o3"])
        self.assertIn("observation o3 is not a current observation", str(caught.exception))
        self.edit_source(source)
        self.no(self.fact_cmd(VALUE, ("o1",)), "observation o1 is not a current observation", "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_holds_on_binds_the_accepted_row_and_its_change_id(self):
        _source, decisions = self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", origin="decision")
        fact = self.typed("fact")[0]
        self.assertEqual((fact["holds_on_list"], fact["holds_on"], fact["holds_on_change"]),
                         (decisions, "r1", self.change_id()))
        self.assertIs(self.by_fact()["f1"]["decision_changed"], False)
        self.change_decision()
        self.assertIs(self.by_fact()["f1"]["decision_changed"], True)

    def test_a_decision_that_is_not_accepted_absent_or_unseen_is_one_neutral_refusal(self):
        _source, decisions = self.ready()
        self.record(PROJECT, "A second decision", owner=ACTOR)   # r2
        rows = self.s.rows(decisions)
        rows[1]["item_status"] = "superseded"
        list_rows.write_rows(self.s.data_path(decisions), rows)
        stored = self.data().read_bytes()
        refusals = [self.fact_cmd(REVISED, ("o2",), "--holds-on", "r2"), self.fact_cmd(REVISED, ("o2",), "--holds-on", "r9")]
        with self.hidden_from(ACTOR_UID, decisions), self.assertRaises(self.pf().FactsError) as unseen:
            self.lib_record(holds_on="r1")
        with self.hidden_from(self.OUTSIDE, decisions), self.assertRaises(self.pf().FactsError) as unshared:
            self.lib_record(holds_on="r1")   # the actor sees it; another reader of the project does not
        stranger = "aaaa0000e0e1"   # in no reader list, so only the decisions gate, read as the actor, can refuse it
        with self.hidden_from(stranger, decisions), self.assertRaises(self.pf().FactsError) as gated:
            self.lib_record(holds_on="r1", actor=stranger)
        texts = [p.stderr for p in refusals] + [f"REFUSED: {e.exception}\n" for e in (unseen, unshared, gated)]
        for proc in refusals:
            self.no(proc, NO_DECISION)
        self.assertEqual(len(set(texts)), 1, f"the refusals differ, so they tell the caller which case it is: {texts}")
        for leak in ("r2", "r9", decisions, "superseded", self.OUTSIDE):
            self.assertNotIn(leak, texts[0])
        self.assertEqual(self.data().read_bytes(), stored)

    def test_replaces_names_the_current_head_of_its_own_metric_only(self):
        self.ready()
        self.ok(self.metric("other", question="Another question?"))
        self.recorded(VALUE, ("o1",))
        first = self.data().read_bytes()
        self.recorded(REVISED, ("o2",), "--replaces", "f1")
        self.assertTrue(self.data().read_bytes().startswith(first), "a revision rewrote the old row")
        stored = self.data().read_bytes()
        again = self.recorded(REVISED, ("o2",), "--replaces", "f1")   # a lost receipt: the same asking again is f2
        self.assertEqual((again["fact"], again["outcome"]), ("f2", "already recorded"))
        self.assertEqual(self.data().read_bytes(), stored)
        other = "9 builder-days"
        refused = self.no(self.fact_cmd(other, ("o2",), "--replaces", "f1"), "fact f1 has already been replaced",
                          "the current revision is f2", "--replaces f2")
        self.assertNotIn(other, refused.stderr)
        self.no(self.fact_cmd(VALUE, ("o1",), "--replaces", "f7"), "--replaces f7 is not a fact of metric core")
        self.no(self.fact_cmd(VALUE, ("o1",), "--replaces", "f2", metric="other"), "is not a fact of metric other")
        self.assertEqual(self.data().read_bytes(), stored)
        self.assertEqual({k: v["status"] for k, v in self.by_fact().items()}, {"f1": "replaced", "f2": "current"})

    def test_the_same_request_returns_the_same_fact_and_writes_nothing(self):
        self.ready()
        a = self.recorded(VALUE, ("o1",), "--request-id", "est-1")
        stored = self.data().read_bytes()
        b = self.recorded(VALUE, ("o1",), "--request-id", "est-1")
        c = self.recorded(VALUE, ("o1",))
        d = self.recorded(VALUE, ("o1",))
        self.assertEqual((a["fact"], b["fact"], b["outcome"]), ("f1", "f1", "already recorded"))
        self.assertEqual((c["fact"], d["fact"], d["outcome"]), ("f2", "f2", "already recorded"))
        self.assertTrue(self.data().read_bytes().startswith(stored))
        self.assertEqual(len(self.typed("fact")), 2)

    def test_the_same_request_id_with_other_asking_and_identical_support_is_refused(self):
        """Only the comparison of what was asked can refuse this: the support (o1, no decision) is the same."""
        self.ready()
        self.recorded(VALUE, ("o1",), "--request-id", "est-1")
        stored = self.data().read_bytes()
        self.no(self.fact_cmd(REVISED, ("o1",), "--request-id", "est-1"), "request est-1 already recorded fact f1 with "
                "other", "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_the_same_asking_against_a_changed_decision_is_refused_and_with_no_id_is_a_new_fact(self):
        """Only the support comparison can refuse this: what was asked is identical, the decision row changed."""
        self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", "--request-id", "est-1")
        auto = self.recorded(REVISED, ("o2",), "--holds-on", "r1")
        self.change_decision()
        stored = self.data().read_bytes()
        self.no(self.fact_cmd(REVISED, ("o2",), "--holds-on", "r1", "--request-id", "est-1"),
                "request est-1 already recorded fact f1 against other support", "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)
        again = self.recorded(REVISED, ("o2",), "--holds-on", "r1")
        self.assertEqual((auto["fact"], again["fact"], again["outcome"]), ("f2", "f3", "recorded"),
                         "a retry keyed on the asking alone handed back the fact made against the old decision")

    def test_a_stored_fact_made_against_other_support_is_refused_on_retry(self):
        """In a consistent Studio an observation's hashes never change, so the comparison is a guard: stand a stored row
        in that says it was made against other support."""
        self.ready()
        self.recorded(VALUE, ("o1",), "--request-id", "est-1")
        rows = self.rows()
        rows[-1]["support_fingerprint"] = "0" * 16
        list_rows.write_rows(self.data(), rows)
        stored = self.data().read_bytes()
        self.no(self.fact_cmd(VALUE, ("o1",), "--request-id", "est-1"), "against other support")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_the_decision_changing_between_the_read_and_the_write_is_refused(self):
        self.ready()
        with self._changing(self.change_decision), self.assertRaises(self.pf().FactsError) as caught:
            self.lib_record(holds_on="r1")
        self.assertIn("the support changed while this was being recorded", str(caught.exception))
        self.assertEqual(self.typed("fact"), [])

    def test_an_observation_read_with_another_hash_under_the_lock_is_refused(self):
        """Stand a reader in for the second reading of the support, under the list's lock."""
        self.ready()
        pf = self.needs_b1()
        real, calls = pf.readable_observations, []

        def reader(root, viewer, project):
            seen = real(root, viewer, project)
            calls.append(viewer)
            if len(calls) > 1:
                seen = dict(seen, rows=[dict(r, slice_sha256="5" * 64) for r in seen["rows"]])
            return seen
        with mock.patch.object(pf, "readable_observations", reader), self.assertRaises(pf.FactsError) as caught:
            self.lib_record()
        self.assertIn("the support changed while this was being recorded", str(caught.exception))
        self.assertEqual(self.typed("fact"), [])

    def test_two_writers_racing_both_land_and_two_revisions_of_one_head_do_not(self):
        self.ready()
        outs = self.racing([self.record_args(VALUE, ("o1",)), self.record_args(REVISED, ("o2",))])
        self.assertEqual([code for code, _o, _e in outs], [0, 0], outs)
        self.assertEqual(sorted(r["fact_id"] for r in self.typed("fact")), ["f1", "f2"])
        outs = self.racing([self.record_args(REVISED, ("o2",), "--replaces", "f1", change="First revision."),
                            self.record_args(REVISED, ("o2",), "--replaces", "f1", change="Second revision.")])
        self.assertEqual(sorted(code for code, _o, _e in outs), [0, 1], outs)
        refusal = next(err for code, _o, err in outs if code)
        self.assertIn("fact f1 has already been replaced; the current revision is f3", refusal)
        self.assertEqual([r.get("replaces") for r in self.typed("fact")], [None, None, "f1"])

    def test_a_kill_at_the_replace_leaves_the_file_whole_and_a_retry_lands_once(self):
        self.ready()
        stored = self.data().read_bytes()
        with self.killed_at_the_replace():
            self.lib_record()
        self.assertEqual(self.data().read_bytes(), stored)
        self.assertEqual(self.lib_record()["fact"], "f1")
        self.assertEqual(self.lib_record()["outcome"], "already recorded")


class Check(_B1):

    def test_a_check_names_the_exact_revision_and_its_support(self):
        pf = self.needs_b1()
        self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1")
        done = self.done("check", "--fact", "f1", "--outcome", "failed", "--reason", REASON, actor=CHECKER)
        check = self.typed("check")[0]
        o2 = self.typed("observation")[1]
        expected = pf._fingerprint([("o2", o2["source_hash"], o2["extraction_hash"], o2["slice_sha256"])],
                                   self.change_id())
        self.assertEqual((done["check"], check["fact_id"], check["outcome"], check["reason"]),
                         ("c1", "f1", "failed", REASON))
        self.assertEqual(check["support_fingerprint"], expected)
        self.assertRegex(check["checked_at"], dl.STAMP)
        fact = self.by_fact()["f1"]
        self.assertEqual((fact["checked"], fact["check_reason"], fact["note"]), ("failed", REASON, None),
                         "the checker's reason must stay apart from the fact's note")
        self.change_decision()
        self.assertEqual(self.by_fact()["f1"]["checked"], "changed since it was checked")

    def test_the_author_cannot_check_and_a_failure_needs_a_reason(self):
        self.ready()
        self.recorded(VALUE, ("o1",))
        stored = self.data().read_bytes()
        self.no(self.check("f1", "yes", actor=ACTOR), "fact f1 was recorded by this caller",
                "someone other than its author")
        self.no(self.check("f1", "failed"), "check needs --reason")
        self.no(self.check("f1", "maybe"), "--outcome is yes or failed")
        self.no(self.check("f9", "yes"), "fact f9 is not a fact of this project's facts list")
        self.assertEqual(self.data().read_bytes(), stored)

    def test_yes_needs_every_support_current_for_the_checker_now(self):
        source, _ = self.ready()
        other = self.file("other.md", "# Other\n\nThe gate is green.\n")
        self.done("observe", "--source", other, "--first", "3", "--last", "3", "--claim", "green")   # o3
        self.recorded(VALUE, ("o1", "o3"))
        stored = self.data().read_bytes()
        with self.hidden_from(dl._Step3.SCRIBE, other), self.assertRaises(self.pf().FactsError) as caught:
            self.lib_check("f1")
        self.assertIn("fact f1 cannot be checked yes", str(caught.exception))
        self.edit_source(source)
        self.no(self.check("f1", "yes"), "fact f1 cannot be checked yes", "Nothing was written")
        self.assertEqual(self.data().read_bytes(), stored)
        self.ok(self.check("f1", "failed", "--reason", "the source changed"))   # a failure may say so

    def test_the_same_check_again_writes_nothing_and_other_asking_or_support_is_refused(self):
        self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1")
        a = self.done("check", "--fact", "f1", "--outcome", "yes", "--request-id", "chk-1", actor=CHECKER)
        stored = self.data().read_bytes()
        b = self.done("check", "--fact", "f1", "--outcome", "yes", "--request-id", "chk-1", actor=CHECKER)
        self.assertEqual((a["check"], b["check"], b["outcome"]), ("c1", "c1", "already recorded"))
        self.no(self.check("f1", "failed", "--reason", REASON, "--request-id", "chk-1"),
                "request chk-1 already recorded check c1 with other")          # asking differs, support identical
        self.ok(self.check("f1", "failed", "--reason", REASON, "--request-id", "chk-2"))
        stored = self.data().read_bytes()
        self.change_decision()   # a yes is now refused outright (DecisionsMoveOn); a failure may still be retried
        self.no(self.check("f1", "failed", "--reason", REASON, "--request-id", "chk-2"),
                "request chk-2 already recorded check c2 against other support")   # asking identical, support differs
        self.assertEqual(self.data().read_bytes(), stored)

    def test_a_second_checker_with_the_same_judgment_is_a_second_check(self):
        """The derived request id names the checker: two independent checks are two judgments, never one."""
        self.ready()
        self.recorded(VALUE, ("o1",))
        first = self.lib_check("f1")
        second = self.lib_check("f1", checker=self.INSIDE)
        self.assertEqual((first["check"], second["check"], second["outcome"]), ("c1", "c2", "recorded"))
        self.assertEqual([r["checker"] for r in self.typed("check")], [dl._Step3.SCRIBE, self.INSIDE])
        self.assertEqual(self.lib_check("f1")["outcome"], "already recorded", "and a retry of one is still a retry")

    def test_a_stored_check_made_against_other_support_is_refused_on_retry(self):
        self.ready()
        self.recorded(VALUE, ("o1",))
        self.ok(self.check("f1", "yes", "--request-id", "chk-1"))
        rows = self.rows()
        rows[-1]["support_fingerprint"] = "0" * 16
        list_rows.write_rows(self.data(), rows)
        self.no(self.check("f1", "yes", "--request-id", "chk-1"), "against other support")

    def test_a_support_read_with_another_hash_under_the_lock_is_refused(self):
        self.ready()
        self.recorded(VALUE, ("o1",))
        pf = self.needs_b1()
        real, calls = pf.readable_observations, []

        def reader(root, viewer, project):
            seen = real(root, viewer, project)
            calls.append(viewer)
            if len(calls) > 1:
                seen = dict(seen, rows=[dict(r, source_hash="5" * 64) for r in seen["rows"]])
            return seen
        with mock.patch.object(pf, "readable_observations", reader), self.assertRaises(pf.FactsError) as caught:
            self.lib_check("f1")
        self.assertIn("the support changed while this was being recorded", str(caught.exception))
        self.assertEqual(self.typed("check"), [])

    def test_two_checkers_racing_both_land_and_a_kill_writes_nothing(self):
        self.ready()
        self.recorded(VALUE, ("o1",))
        outs = self.racing([("check", "--fact", "f1", "--outcome", "yes"),
                            ("check", "--fact", "f1", "--outcome", "failed", "--reason", REASON)], actor=CHECKER)
        self.assertEqual([code for code, _o, _e in outs], [0, 0], outs)
        self.assertEqual(sorted(r["check_id"] for r in self.typed("check")), ["c1", "c2"])
        stored = self.data().read_bytes()
        with self.killed_at_the_replace():
            self.lib_check("f1", "failed", reason="another reason")
        self.assertEqual(self.data().read_bytes(), stored)


class DecisionsMoveOn(_B1):
    """Argus, reading c03c614073: a yes must not stand on a decision that is no longer the accepted row the fact was
    bound to. Each of the three tests (acceptance, the bound row and change id, visibility) gets a case only it can
    refuse; the plain case is a real supersession through the decisions list's own propose and accept."""

    def supersede(self) -> str:
        """r1 replaced through the decisions list's own gestures: a proposal from a filed source, accepted by its
        owner (the researcher). The id of the accepted replacement."""
        row = self.last_json(self.ok(self.propose(self.file("closure.md", dl.CLOSURE))))["row"]
        self.ok(self.s.project("decisions", PROJECT, "accept", "--proposal", row))
        self.assertEqual(next(r for r in self.s.rows(str(self.named(PROJECT))) if r["item_id"] == "r1")["item_status"],
                         "superseded")
        return row

    def bound_fact(self):
        _source, decisions = self.ready()
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", origin="decision")
        return decisions

    def doctor_status(self, decisions, status="superseded"):
        """A decision row whose status moved with no change record: only the acceptance test can see it."""
        rows = self.s.rows(decisions)
        rows[0]["item_status"] = status
        list_rows.write_rows(self.s.data_path(decisions), rows)

    def yes_refused(self, proc):
        self.no(proc, "fact f1 cannot be checked yes", "Nothing was written")
        for leak in ("r1", "r2", str(self.named(PROJECT)), "superseded", self.OUTSIDE):
            self.assertNotIn(leak, proc.stderr)

    def test_a_superseded_decision_refuses_a_yes_keeps_a_failure_and_needs_a_fresh_binding(self):
        self.bound_fact()
        replacement = self.supersede()
        first = self.data().read_bytes()
        self.yes_refused(self.check("f1", "yes"))
        self.assertEqual(self.data().read_bytes(), first)
        self.ok(self.check("f1", "failed", "--reason", REASON))
        fact = self.by_fact()["f1"]
        self.assertEqual((fact["checked"], fact["decision_changed"]), ("failed", True))
        self.recorded(REVISED, ("o2",), "--holds-on", replacement, "--replaces", "f1", origin="decision",
                      change="The estimate now holds on the decision that replaced r1.")
        self.ok(self.check("f2", "yes"))
        facts = self.by_fact()
        self.assertEqual((facts["f2"]["checked"], facts["f2"]["decision_changed"]), ("yes", False))
        self.assertTrue(self.data().read_bytes().startswith(first), "an old row was edited")

    def test_a_prior_yes_reads_changed_once_its_decision_is_superseded(self):
        self.bound_fact()
        self.ok(self.check("f1", "yes"))
        self.supersede()
        fact = self.by_fact()["f1"]
        self.assertEqual((fact["checked"], fact["decision_changed"]), (CHANGED, True))

    def test_only_the_acceptance_test_refuses_a_decision_no_longer_accepted_at_the_same_change(self):
        decisions = self.bound_fact()
        self.ok(self.check("f1", "yes"))
        self.doctor_status(decisions)
        self.yes_refused(self.check("f1", "yes", "--request-id", "after"))
        self.assertEqual(self.by_fact()["f1"]["checked"], CHANGED, "the old yes stands on a decision not accepted")

    def test_only_the_bound_change_comparison_refuses_an_accepted_decision_that_changed(self):
        self.bound_fact()
        self.change_decision()   # still accepted, still visible to all; only its change id moved
        self.yes_refused(self.check("f1", "yes"))
        self.ok(self.check("f1", "failed", "--reason", REASON))

    def test_only_visibility_refuses_a_decisions_list_another_reader_of_the_project_cannot_see(self):
        decisions = self.bound_fact()
        with self.hidden_from(self.OUTSIDE, decisions), self.assertRaises(self.pf().FactsError) as caught:
            self.lib_check("f1")
        self.assertIn("fact f1 cannot be checked yes", str(caught.exception))
        with self.hidden_from(dl._Step3.SCRIBE, decisions), self.assertRaises(self.pf().FactsError) as checker:
            self.lib_check("f1")   # the checker itself cannot read it
        self.assertEqual(str(caught.exception), str(checker.exception))
        self.assertEqual(self.typed("check"), [])

    def test_a_viewer_who_cannot_read_the_decision_never_sees_a_yes(self):
        decisions = self.bound_fact()
        self.ok(self.check("f1", "yes"))
        with self.hidden_from(ACTOR_UID, decisions):
            fact = self.by_fact()["f1"]
        self.assertEqual((fact["checked"], fact["decision_changed"]), (CHANGED, None))


CHANGED = "changed since it was checked"


class WhoMayKnow(_B1):

    def test_a_denied_actor_and_a_denied_viewer_are_refused_on_every_command(self):
        pf = self.needs_b1()
        self.ready()
        self.recorded(VALUE, ("o1",))
        self.scope(PROJECT, "private")
        self.scope(str(self.listed()), "private")
        before = self.written()
        calls = {"metric": lambda who, caller: pf.metric(self.root, PROJECT, metric_id="x", question=QUESTION,
                                                         basis=BASIS, unit="d", actor=who, viewer=caller),
                 "record": lambda who, caller: self.lib_record(actor=who, viewer=caller),
                 "check": lambda who, caller: pf.check(self.root, PROJECT, fact="f1", outcome="yes", actor=who,
                                                       viewer=caller)}
        refusals = []
        with self.as_restricted():
            for name, call in calls.items():
                for who, caller in ((self.OUTSIDE, self.INSIDE), (self.INSIDE, self.OUTSIDE)):   # actor, then viewer
                    with self.assertRaises(pf.FactsError, msg=f"{name}: actor {who}, caller {caller}") as caught:
                        call(who, caller)
                    refusals.append(str(caught.exception))
            with self.assertRaises(pf.FactsError) as caught:
                pf.facts_view(self.root, self.OUTSIDE, PROJECT)
            refusals.append(str(caught.exception))
        for refusal in refusals:
            self.assertIn("is unavailable to this caller", refusal)
            for leak in (self.OUTSIDE, self.INSIDE, VALUE, QUESTION):
                self.assertNotIn(leak, refusal)
        self.assertEqual(self.written(), before)

    def test_a_viewer_who_may_not_read_a_cited_source_gets_it_withheld_and_never_a_yes(self):
        source, _ = self.ready()
        self.recorded(REVISED, ("o2",), "--note", NOTE)
        self.ok(self.check("f1", "yes", "--reason", REASON))
        listed = str(self.listed())
        self.scope(PROJECT, "ship")
        self.scope(listed, "ship")
        self.scope(source, "ship")
        for parent in dl._members(self.entry(source).get("member_of")):
            if parent not in (PROJECT, dl.SIBLING):
                self.scope(parent, "ship")
        self.scope(source, "private")
        with self.as_restricted():
            outside = self.view(self.OUTSIDE)
        fact = outside["facts"][0]
        self.assertEqual(fact["support"], [{"obs_id": "o2", "source": None, "first_line": None, "last_line": None,
                                            "status": "withheld"}])
        self.assertNotEqual(fact["checked"], "yes")
        self.assertTrue(fact["withheld"])
        text = json.dumps(outside, ensure_ascii=False)
        for secret in (REVISED, NOTE, CHANGE, REASON, OFFER, CORE):
            self.assertNotIn(secret, text)
        self.assertEqual([m["metric_id"] for m in outside["metrics"]], ["core"])


class SideDoors(_B1):

    def test_the_new_rows_hold_no_quote_and_are_neither_indexed_nor_listed(self):
        self.ready()
        before = self.holding(OFFER)
        self.recorded(REVISED, ("o2",), "--holds-on", "r1", "--note", NOTE)
        self.ok(self.check("f1", "yes"))
        for row in self.typed("metric") + self.typed("fact") + self.typed("check"):
            text = json.dumps(row, ensure_ascii=False)
            for quote in (CORE, OFFER, EXCERPT.splitlines()[6]):
                self.assertNotIn(quote, text)
            self.assertNotIn("span_text", row)
        self.assertEqual(self.holding(OFFER) - before, set())
        listed = str(self.listed())
        self.s.freshen([listed])
        self.assertEqual([t for t in list_rows.list_row_tuples(self.root) if t[0] == listed], [])
        self.assertEqual(pa.ReadingIsGated.indexed_rows(self, listed), 0)
        with self.assertRaises(list_rows.ListRowError):
            list_rows.read_rows(self.data())
        for args in (("show", listed), ("set", listed, "f1", "--field", "value=1", "--as", ACTOR),
                     ("drop", listed, "c1", "--as", ACTOR)):
            self.no(self.s.lst(*args), pa.GENERIC_WORDS)


if __name__ == "__main__":   # run as a script, it runs its cases rather than printing nothing (Metis 3183)
    import unittest
    unittest.main()
