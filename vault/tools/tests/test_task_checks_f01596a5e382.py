"""v1.106 item 9 f01596a5e382 — a task's checks are read at its close, and only a traced,
independent, bound review counts as a pass.

Scope: agents/talos/.tropo-capsule/workspace/t137/item9/scope.md (talos-t137), Argus A229's
rulings evt_b51c083be28ac6fe_00004185 (L1 to L7 bounds) and _00004187 (delegated review).
One test per scope test (1 to 9), then delegation, the one-agent Studio, reopen, receipt
tampering and fabrication, a person's words, legacy readers and the bad-argument refusal.

Every test drives the real command line, tropo-close-task.py as a subprocess, in the same
streams-mode surrogate Studio the v1.102 spec B tests use (GIT_* and TROPO_* scrubbed), never
the real bus. The mutation harness beside this file (mutate_task_checks_f01596a5e382.py) plants
one mistake per test in the product and shows each test go red by assertion.

    cd vault/tools && python3 -m unittest tests.test_task_checks_f01596a5e382 -v
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import subprocess

try:
    from .test_customer_event_bus import _clean_env
    from .test_v1102_rest_b_f0153c38450b import CLOSE_KEYS, STUDIO, Studio
except ImportError:
    from test_customer_event_bus import _clean_env
    from test_v1102_rest_b_f0153c38450b import CLOSE_KEYS, STUDIO, Studio

#: Every variable lib/tool_log.session_key reads a harness session id from. Each run clears
#: them all and sets only what the test names: the shell running the tests may carry its own.
SESSION_VARS = ("TROPO_BOOT_READ_HARNESS", "TROPO_BOOT_READ_SESSION_ID", "CODEX_THREAD_ID",
                "CODEX_SESSION_ID")
CLOSER_SESSION, CHECKER_SESSION = "closer-session-1", "checker-session-2"


class CheckStudio(Studio):
    """The spec B surrogate, with the harness session each run reports set explicitly."""

    session = CLOSER_SESSION

    def __init__(self, base: Path):
        super().__init__(base)
        # tool_log screens a session id against this registry; without it no id is observable.
        registry = Path("vault") / "schema" / "tool-telemetry-registry.json"
        (self.root / registry).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(STUDIO / registry, self.root / registry)

    def run(self, tool: str, *args: str, env: dict | None = None):
        if env is None:
            env = {k: v for k, v in _clean_env().items() if k not in SESSION_VARS}
            if self.session:
                env.update(TROPO_BOOT_READ_HARNESS="claude", TROPO_BOOT_READ_SESSION_ID=self.session)
        return super().run(tool, *args, env=env)

BODY = """## Intent

Fixture task.

## Verification

- agent: the page renders the closed task's checks
- command: `python3 -m unittest tests.test_x` passes
- the board shows the gap

**Verification method:** peer-review
"""
CRITERION_WORDS = ("renders the closed task", "tests.test_x", "board shows the gap")
REASON_WORDS = "the board still hides it"


class _Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="task-checks-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.studio = CheckStudio(self.tmp)
        self.root = self.studio.root
        self.result = self.root / "work" / "result.txt"
        self.result.parent.mkdir(parents=True, exist_ok=True)
        self.result.write_text("the built page\n", encoding="utf-8")
        self.receipts = 0

    # ── helpers ─────────────────────────────────────────────────────────────

    def task(self, uid: str, body: str = BODY, **fields):
        return self.studio.task(uid, body=body, **fields)

    def preview(self, uid: str) -> tuple:
        done = self.studio.run("tropo-close-task.py", uid, "--show-criteria")
        self.assertEqual(done.returncode, 0, done.stderr)
        match = re.search(r"digest ([0-9a-f]{64}), review round (\d+)", done.stdout)
        self.assertTrue(match, done.stdout)
        return match.group(1), int(match.group(2)), done

    def looked_at(self) -> list:
        return [{"ref": "work/result.txt",
                 "sha256": hashlib.sha256(self.result.read_bytes()).hexdigest()}]

    def receipt(self, uid: str, verdicts=None, *, checker="bob", review="party", digest=None,
                round_=None, looked_at=None, **extra) -> Path:
        got_digest, got_round, _ = self.preview(uid)
        if verdicts is None:
            verdicts = [{"n": n, "verdict": "pass", "evidence": f"saw criterion {n} hold",
                         "reason": "as stated"} for n in (1, 2, 3)]
        body = {"task": uid, "criteria_digest": digest or got_digest,
                "round": got_round if round_ is None else round_, "checker": checker,
                "review": review, "dispatch": "asked by carol on the bus; own session",
                "looked_at": self.looked_at() if looked_at is None else looked_at,
                "verdicts": verdicts, **extra}
        self.receipts += 1
        path = self.tmp / f"receipt-{uid}-{self.receipts}.json"
        path.write_text(json.dumps(body, indent=1), encoding="utf-8")
        return path

    def record(self, uid: str, path: Path, as_: str = "bob", *more: str,
               session=CHECKER_SESSION):
        """The checker records, by default from a session of its own, not the closer's."""
        closing, self.studio.session = self.studio.session, session
        try:
            return self.studio.run("tropo-close-task.py", uid, "--record-verdicts", str(path),
                                   "--as", as_, *more)
        finally:
            self.studio.session = closing

    def recorded(self, uid: str, path: Path, as_: str = "bob", session=CHECKER_SESSION):
        done = self.record(uid, path, as_, session=session)
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        return done

    def close(self, uid: str, *args: str, resolution: str = "done", as_: str = "carol"):
        done = self.studio.close(uid, resolution, *args, as_=as_)
        self.assertEqual(done.returncode, 0, f"{done.stdout}\n{done.stderr}")
        self.assertEqual(self.studio.front(uid).get("status"), "closed")
        return done

    def section(self, uid: str) -> dict:
        return self.studio.sections(uid)[-1]

    def lines(self, uid: str) -> dict:
        return {line["n"]: line for line in self.section(uid)["verdicts"]}

    def review_messages(self, uid: str) -> list:
        return [e for e in self.studio.bus_events()
                if e.get("type") == "tropo.message.sent"
                and isinstance((e.get("data") or {}).get("review_receipt"), dict)
                and e["data"].get("work") == uid]

    def assertAllUnchecked(self, uid: str, *words: str):
        lines = self.lines(uid)
        self.assertTrue(lines)
        for n, line in lines.items():
            self.assertEqual(line["verdict"], "unchecked", f"criterion {n}: {line}")
            for word in words:
                self.assertIn(word, line["why"], f"criterion {n}: {line}")
        self.assertEqual(self.section(uid)["checks"]["counts"]["pass"], 0)


# ---------------------------------------------------------------------------
# The scope's nine tests.
# ---------------------------------------------------------------------------

class ScopeTests(_Checks):
    def test_1_a_passing_party_review_records_pass_and_names_the_checker(self):
        uid = "9a000001"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        done = self.close(uid, "--verdicts", str(path))
        section = self.section(uid)
        self.assertEqual([line["verdict"] for line in section["verdicts"]], ["pass"] * 3, done.stderr)
        checks = section["checks"]
        self.assertEqual((checks["outcome"], checks["checker"], checks["review"]),
                         ("checked", "bob", "party"))
        self.assertEqual(checks["checker_party"], "bbbb1111")
        self.assertEqual(checks["recorded_in"], self.review_messages(uid)[0]["event_uid"])
        self.assertEqual(checks["receipt_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        events = self.studio.closed_events(uid)
        self.assertEqual(len(events), 1)
        self.assertEqual(set(events[0]["data"]), CLOSE_KEYS)
        self.assertIn("(checks by bob: 3 pass, 0 not_yet, 0 not_applicable, 0 unchecked)",
                      events[0]["data"]["headline"])
        # Criterion and reason text stay off the bus: in the close event and the review record.
        on_bus = json.dumps([events[0], *self.review_messages(uid)])
        for word in CRITERION_WORDS + ("saw criterion", "as stated"):
            self.assertNotIn(word, on_bus)

    def test_2_a_checker_the_studio_cannot_resolve_is_unchecked(self):
        uid = "9a000002"
        self.task(uid)
        path = self.receipt(uid, checker="zed")
        refused = self.record(uid, path, "bob")
        self.assertEqual(refused.returncode, 2, refused.stdout)        # not bob's own receipt
        self.assertEqual(self.review_messages(uid), [])
        done = self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "'zed' does not resolve")
        self.assertIn("does not resolve", done.stderr)

    def test_3_the_closer_under_another_spelling_is_unchecked(self):
        spellings = {"9a000031": "carol", "9a000032": "cccc1111", "9a000033": "c0c0c0c0",
                     "9a000034": "carol-t137"}
        for uid, spelling in spellings.items():
            with self.subTest(spelling=spelling):
                self.task(uid)
                path = self.receipt(uid, checker=spelling)
                self.recorded(uid, path, "carol")            # the closer records her own review
                self.close(uid, "--verdicts", str(path))
                self.assertAllUnchecked(uid, "is the closer")
        # The owner, and an acceptor written as a principal uid, did the work too.
        cases = {"9a000035": ({}, "alice", "is the owner"),
                 "9a000036": ({"accepted_by": "[{accepted_by_uid: 'b0b0b0b0', date_accepted: '2026-12-01'}]"},
                              "bob", "is the accepted_by")}
        for uid, (fields, checker, words) in cases.items():
            with self.subTest(checker=checker):
                self.task(uid, **fields)
                path = self.receipt(uid, checker=checker)
                self.recorded(uid, path, checker)
                self.close(uid, "--verdicts", str(path))
                self.assertAllUnchecked(uid, words)

    def test_4_a_criterion_or_a_result_edited_after_the_review_is_unchecked(self):
        uid = "9a000041"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        record = self.studio.path(uid)
        record.write_text(record.read_text(encoding="utf-8").replace(
            "the board shows the gap", "the board shows any gap"), encoding="utf-8")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "the criteria changed since the review")

        uid = "9a000042"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        self.result.write_text("the built page, edited after the review\n", encoding="utf-8")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "the result changed since the review: work/result.txt")

    def test_5_a_not_yet_line_stays_visible_on_the_closed_record(self):
        uid = "9a000005"
        self.task(uid)
        path = self.receipt(uid, [
            {"n": 1, "verdict": "pass", "evidence": "rendered", "reason": "seen"},
            {"n": 2, "verdict": "not_applicable", "reason": "no such suite in this build"},
            {"n": 3, "verdict": "not_yet", "evidence": "board page", "reason": REASON_WORDS}])
        self.recorded(uid, path)
        done = self.close(uid, "--verdicts", str(path))
        self.assertEqual([line["verdict"] for line in self.section(uid)["verdicts"]],
                         ["pass", "not_applicable", "not_yet"])
        self.assertEqual(self.section(uid)["checks"]["outcome"], "gaps")
        gaps = self.section(uid)["check_gaps"]
        self.assertEqual(len(gaps), 1, gaps)
        self.assertIn("criterion 3 is not_yet", gaps[0])
        self.assertIn(REASON_WORDS, gaps[0])
        self.assertIn("1 not_yet", done.stderr)
        self.assertIn("1 not_yet", self.studio.closed_events(uid)[0]["data"]["headline"])

    def test_6_legacy_prose_is_one_verbatim_block_and_no_section_records_no_pass(self):
        uid = "9a000061"
        prose = ("Run the board by hand and check: the gap shows.\n"
                 "- and the count matches\n\n"
                 "Done means Mike sees it.")
        self.task(uid, body=f"## Verification\n\n{prose}\n\n**Verification method:** manual\n")
        _digest, _round, shown = self.preview(uid)
        self.assertIn("criteria: block", shown.stdout)
        self.assertIn("1. [block] Run the board by hand", shown.stdout)
        self.assertNotIn("2. [", shown.stdout)
        self.close(uid)
        criteria = self.section(uid)["criteria"]
        self.assertEqual(criteria, [{"n": 1, "method": "block", "text": prose}])

        uid = "9a000062"
        self.task(uid, body="## Intent\n\nNo verification section.\n")
        done = self.close(uid)
        checks = self.section(uid)["checks"]
        self.assertEqual((checks["outcome"], checks["counts"]["pass"]), ("no_criteria", 0))
        self.assertIn("no ## Verification section", done.stderr)
        self.assertIn("records no pass", done.stderr)

    def test_7_a_failed_event_is_resent_from_the_stored_section_with_no_receipt_read(self):
        uid = "9a000007"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        with self.studio.emit_fails():
            done = self.studio.close(uid, "done", "--verdicts", str(path))
        self.assertEqual(done.returncode, 3, done.stderr)
        stored = self.section(uid)
        path.unlink()                                  # the receipt is gone: it is never re-read
        done = self.studio.close(uid, "done")
        self.assertEqual(done.returncode, 0, done.stderr)
        events = self.studio.closed_events(uid)
        self.assertEqual(len(events), 1, done.stdout)
        self.assertEqual(events[0]["data"]["headline"], stored["headline"])
        self.assertIn("(checks by bob: 3 pass", events[0]["data"]["headline"])
        self.assertEqual(set(events[0]["data"]), CLOSE_KEYS)

    def test_8_a_close_with_no_receipt_behaves_as_today_plus_the_warning(self):
        uid = "9a000008"
        self.task(uid)
        before = set(self.studio.front(uid))
        done = self.close(uid, "--verifier", "bob", "--evidence", "e1")
        front = self.studio.front(uid)
        self.assertEqual(set(front) - before,
                         {"resolution", "closed_at", "closed_by", "verifier", "evidence",
                          "close_change_id", "modified", "modified_by"})
        data = self.studio.closed_events(uid)[0]["data"]
        self.assertEqual(set(data), CLOSE_KEYS)
        self.assertEqual(data["headline"], f"{uid} closed done by carol: Task {uid}")
        self.assertAllUnchecked(uid, "no review receipt was given")
        warned = [line for line in done.stderr.splitlines() if line.startswith("WARN: checks:")]
        self.assertTrue(warned, done.stderr)

    def test_9_a_second_reader_given_only_the_record_finds_the_gap(self):
        uid = "9a000009"
        self.task(uid)
        path = self.receipt(uid, [
            {"n": 1, "verdict": "pass", "evidence": "rendered", "reason": "seen"},
            {"n": 2, "verdict": "pass", "evidence": "ran it", "reason": "OK"},
            {"n": 3, "verdict": "not_yet", "evidence": "board page", "reason": REASON_WORDS}])
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        alone = Path(tempfile.mkdtemp(prefix="second-reader-", dir=self.tmp)) / "record.md"
        shutil.copy2(self.studio.path(uid), alone)
        # A reader with no tool, no bus and no conversation: the record's own text, read as
        # markdown lines with one JSON value each.
        found = []
        for line in alone.read_text(encoding="utf-8").splitlines():
            if line.startswith("- check_gaps: "):
                found += json.loads(line[len("- check_gaps: "):])
        self.assertEqual(len(found), 1, found)
        self.assertIn("criterion 3 is not_yet (the board shows the gap)", found[0])
        self.assertIn(REASON_WORDS, found[0])


# ---------------------------------------------------------------------------
# Beyond the nine: delegation, one agent, reopen, tampering, a person, readers, bad arguments.
# ---------------------------------------------------------------------------

class DelegatedAndUntraced(_Checks):
    def test_a_delegated_review_is_kept_as_reported_and_recorded_unchecked(self):
        uid = "9b000001"
        self.task(uid)
        path = self.receipt(uid, [
            {"n": 1, "verdict": "pass", "evidence": "rendered", "reason": "seen"},
            {"n": 2, "verdict": "pass", "evidence": "ran it", "reason": "OK"},
            {"n": 3, "verdict": "not_yet", "evidence": "board", "reason": REASON_WORDS}],
            checker="cold-reviewer", review="delegated")
        refused = self.record(uid, path, "carol")
        self.assertEqual(refused.returncode, 2, refused.stdout)
        done = self.close(uid, "--verdicts", str(path))
        lines = self.lines(uid)
        self.assertEqual([lines[n].get("reported") for n in (1, 2, 3)], ["pass", "pass", "not_yet"])
        self.assertAllUnchecked(uid, "delegated review", "cold dispatch")
        gap = self.section(uid)["check_gaps"][2]
        self.assertIn("the review reported not_yet", gap)
        self.assertIn(REASON_WORDS, gap)
        self.assertIn("checks by a delegated review", self.studio.closed_events(uid)[0]["data"]["headline"])
        self.assertIn("delegated review", done.stderr)

    def test_a_receipt_nobody_recorded_is_unchecked(self):
        uid = "9b000002"
        self.task(uid)
        path = self.receipt(uid)                 # names bob; bob never recorded it
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "never recorded this receipt")

    def test_a_record_planted_under_another_party_is_unchecked(self):
        uid = "9b000003"
        self.task(uid)
        path = self.receipt(uid)
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        self.studio.emit("--type", "tropo.message.sent", "--work", uid, "--data", json.dumps(
            {"from": "carol", "to": "alice", "body": "review", "work": uid,
             "review_receipt": {"task": uid, "receipt_sha256": sha}}), as_="carol")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "recorded by another party")

    def test_a_receipt_edited_after_it_was_recorded_is_unchecked(self):
        uid = "9b000004"
        self.task(uid)
        path = self.receipt(uid, [
            {"n": 1, "verdict": "pass", "evidence": "rendered", "reason": "seen"},
            {"n": 2, "verdict": "pass", "evidence": "ran it", "reason": "OK"},
            {"n": 3, "verdict": "not_yet", "evidence": "board", "reason": REASON_WORDS}])
        self.recorded(uid, path)
        receipt = json.loads(path.read_text(encoding="utf-8"))
        receipt["verdicts"][2] = {"n": 3, "verdict": "pass", "evidence": "board", "reason": "fine"}
        path.write_text(json.dumps(receipt), encoding="utf-8")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "the receipt changed after the checker recorded it")

    def test_a_pass_without_bound_evidence_is_unchecked(self):
        uid = "9b000005"
        self.task(uid)
        path = self.receipt(uid, looked_at=[])
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "no bound evidence")

    def test_one_agent_studio(self):
        # Only carol: no other agent, no other principal but the human.
        for slug, entry in (("alice", "a11ce001"), ("bob", "b0b00001")):
            (self.root / "vault" / "agents" / f"{entry}.md").unlink()
        for uid in ("a1a1a1a1", "b0b0b0b0"):
            self.studio.path(uid).unlink()
        uid = "9b000006"
        self.task(uid, owner=None)          # the closer is the one doer
        self_review = self.receipt(uid, checker="carol")
        done = self.record(uid, self_review, "carol", "--to", "carol")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.close(uid, "--verdicts", str(self_review))
        self.assertAllUnchecked(uid, "is the closer")
        for n, (checker, review, words) in enumerate((("cold-reviewer", "delegated", "delegated review"),
                                                      ("bob", "party", "'bob' does not resolve")), 7):
            with self.subTest(review=review):
                uid = f"9b00000{n}"
                self.task(uid, owner="carol")
                path = self.receipt(uid, checker=checker, review=review)   # fabricated by carol
                self.close(uid, "--verdicts", str(path))
                self.assertAllUnchecked(uid, words)


class ReopenAndRefusals(_Checks):
    def test_a_reopen_starts_a_new_round(self):
        uid = "9c000001"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        self.assertEqual(self.section(uid)["checks"]["outcome"], "checked")
        refused = self.record(uid, path)
        self.assertEqual(refused.returncode, 2, refused.stdout)
        self.assertIn("is closed", refused.stderr)
        self.studio.hand_edit(uid, {"status": "active"}, drop=("resolution",))   # Rule 7
        _digest, round_now, _ = self.preview(uid)
        self.assertEqual(round_now, 2)
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "the review was for round 1 and this close is round 2")

    def test_a_missing_or_unreadable_receipt_is_refused_and_writes_nothing(self):
        uid = "9c000002"
        self.task(uid)
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        for path in (self.tmp / "absent.json", bad):
            with self.subTest(path=path.name):
                before = self.studio.bytes(uid)
                done = self.studio.close(uid, "done", "--verdicts", str(path))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertEqual(self.studio.bytes(uid), before)
                self.assertEqual(self.studio.closed_events(uid), [])
                self.assertIn("--verdicts", done.stderr)

    def test_a_readable_receipt_with_a_defect_closes(self):
        uid = "9c000003"
        self.task(uid)
        path = self.tmp / "list.json"
        path.write_text("[1, 2]", encoding="utf-8")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "not a JSON object")

    def test_rejected_and_cancelled_record_not_applicable_with_the_reason(self):
        self.task("9c000004", status="new")
        self.task("9c000005")
        done = self.close("9c000004", resolution="rejected")
        self.assertEqual({line["verdict"] for line in self.section("9c000004")["verdicts"]},
                         {"not_applicable"})
        self.assertEqual(self.section("9c000004")["verdicts"][0]["reason"],
                         "the task was closed rejected")
        self.assertEqual([line for line in done.stderr.splitlines() if line.startswith("WARN")
                          and "index not refreshed" not in line], [])
        self.close("9c000005", "--note", "superseded by 9c000006", resolution="cancelled")
        self.assertEqual(self.section("9c000005")["verdicts"][0]["reason"], "superseded by 9c000006")
        self.assertEqual(self.section("9c000005")["checks"]["outcome"], "not_applicable")

    def test_show_criteria_writes_nothing_and_matches_the_close(self):
        uid = "9c000006"
        self.task(uid)
        before = self.studio.bytes(uid)
        digest, round_now, shown = self.preview(uid)
        self.assertEqual(self.studio.bytes(uid), before)
        self.assertIn("1. [agent] the page renders", shown.stdout)
        self.assertIn("2. [command] `python3 -m unittest", shown.stdout)
        self.assertIn("3. [unmarked] the board shows the gap", shown.stdout)
        self.assertIn("alice (owner)", shown.stdout)
        self.close(uid)
        checks = self.section(uid)["checks"]
        self.assertEqual((checks["criteria_digest"], checks["round"]), (digest, round_now))


class PersonWords(_Checks):
    BODY = "## Verification\n\n- person: Pat approves the wording\n- agent: the page renders\n"

    #: The tasks these cases close. A person's words approve the task they name, so each event names them.
    ABOUT = " (about tasks 9d000001 9d000002 9d000003 9d000004 9d000005 9d000011 9d000012 9d000013 9d000021)"

    def said(self, body: str, as_: str = "bob") -> str:
        data = {"from": as_, "body": body + self.ABOUT}
        return self.studio.emit("--type", "tropo.message.sent", "--data", json.dumps(data), as_=as_)["event_uid"]

    def person_close(self, uid: str, words: str, person: str, said_in: str, *, record=True,
                     review="party", **fields) -> dict:
        self.task(uid, body=self.BODY, **fields)
        path = self.receipt(uid, [
            {"n": 1, "verdict": "pass", "evidence": "their message", "reason": "approved",
             "person": person, "words": words, "said_in": said_in},
            {"n": 2, "verdict": "pass", "evidence": "rendered", "reason": "seen"}], review=review)
        if record:
            self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        return self.lines(uid)

    def test_a_persons_words_count_only_where_they_are_recorded(self):
        said = self.said("Pat Human said: the wording is right")
        unnamed = self.said("someone said: the wording is right")
        cases = (("9d000001", "the wording is right", "e1e10001", said, None),
                 ("9d000002", "ship it as is", "e1e10001", said, "do not appear"),
                 ("9d000003", "i", "e1e10001", said, "do not appear"),          # word boundaries
                 ("9d000004", "the wording is right", "alice", said, "no human principal"),
                 ("9d000005", "the wording is right", "e1e10001", unnamed, "does not name the person"))
        for uid, words, person, said_in, why in cases:
            with self.subTest(uid=uid, words=words, person=person):
                lines = self.person_close(uid, words, person, said_in)
                self.assertEqual(lines[2]["verdict"], "pass")
                if why is None:
                    self.assertEqual(lines[1]["verdict"], "pass", lines[1])
                else:
                    self.assertEqual(lines[1]["verdict"], "unchecked")
                    self.assertIn(why, lines[1]["why"])

    def test_a_person_line_needs_everything_every_line_needs(self):
        # The fault the independent reader found: the closer puts the words on the bus herself,
        # cites them, and never has the receipt recorded.
        own = self.said("Pat Human said: the wording is right", as_="carol")
        by_owner = self.said("Pat Human said: the wording is right", as_="alice")
        by_bob = self.said("Pat Human said: the wording is right")
        cases = (("9d000011", own, {"record": False}, ("never recorded", "sent by the closer")),
                 ("9d000012", by_bob, {"review": "delegated", "record": False}, ("delegated review",)),
                 ("9d000013", by_owner, {}, ("sent by the owner",)))
        for uid, said_in, how, words in cases:
            with self.subTest(uid=uid):
                lines = self.person_close(uid, "the wording is right", "e1e10001", said_in, **how)
                self.assertEqual(lines[1]["verdict"], "unchecked", lines[1])
                for word in words:
                    self.assertIn(word, lines[1]["why"])

    def test_a_doer_cannot_be_the_person(self):
        said = self.said("Pat Human said: the wording is right")
        lines = self.person_close("9d000021", "the wording is right", "e1e10001", said,
                                  assigned_to="'e1e10001'")
        self.assertEqual(lines[1]["verdict"], "unchecked", lines[1])
        self.assertIn("the person 'e1e10001' is the assigned_to", lines[1]["why"])


class SessionsAndNames(_Checks):
    """Fix round, faults 2 to 4: the closer's own session, unlinkable doers, near headings."""

    def test_a_review_recorded_from_the_closers_own_session_is_unchecked(self):
        uid = "9g000001"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path, session=CLOSER_SESSION)      # --as bob, from carol's session
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "recorded from the closer's own session")

    def test_a_pass_says_what_it_rests_on_and_an_unobservable_session_is_named(self):
        uid = "9g000002"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        checks = self.section(uid)["checks"]
        self.assertEqual(checks["outcome"], "checked")
        self.assertIn("recorded under bob", checks["trace"])
        self.assertIn("the Studio does not authenticate names", checks["trace"])
        self.assertEqual(checks["session"], "a different session id was reported at the recording")
        for uid, recording, closing, side in (("9g000003", None, CLOSER_SESSION, "the recording"),
                                              ("9g000004", CHECKER_SESSION, None, "the closing")):
            with self.subTest(side=side):
                self.task(uid)
                path = self.receipt(uid)
                self.recorded(uid, path, session=recording)
                self.studio.session = closing
                try:
                    done = self.close(uid, "--verdicts", str(path))
                finally:
                    self.studio.session = CLOSER_SESSION
                checks = self.section(uid)["checks"]
                self.assertEqual(checks["outcome"], "checked")        # behaves as before
                self.assertIn(f"not observable: {side} session", checks["session"])
                self.assertIn("not observable", done.stderr)

    def test_a_doer_spelled_slug_dash_anything_or_unresolvable_cannot_be_told_from_the_checker(self):
        for uid, owner, words in (("9g000011", "bob-phase1b", "is the owner (bob-phase1b)"),
                                  ("9g000012", "zed-phase1b", "independence cannot be proven")):
            with self.subTest(owner=owner):
                self.task(uid, owner=owner)
                path = self.receipt(uid)
                done = self.record(uid, path, "bob", "--to", "alice")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.close(uid, "--verdicts", str(path))
                self.assertAllUnchecked(uid, words)

    def test_a_near_heading_is_named_and_not_read(self):
        uid = "9g000021"
        self.task(uid, body="## Acceptance Criteria\n\n- the page renders\n")
        done = self.close(uid)
        checks = self.section(uid)["checks"]
        self.assertEqual((checks["outcome"], self.section(uid)["criteria"]), ("no_criteria", []))
        self.assertIn("'## Acceptance Criteria', which is not read", checks["missing_proof"][0])
        self.assertIn("## Acceptance Criteria", done.stderr)


class UntestedGuards(_Checks):
    """Fix round: each guard an independent reader removed with all 22 first tests still green."""

    def test_assigned_to_is_a_doer(self):
        uid = "9h000001"
        self.task(uid, assigned_to="bob")
        path = self.receipt(uid)
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "is the assigned_to")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.root), "-c", "user.name=fixture",
                               "-c", "user.email=fixture@example.invalid", *args],
                              capture_output=True, text=True, env=_clean_env())
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def test_a_looked_at_commit_that_moved_is_unchecked(self):
        # A Git Studio: everything committed, and the bus's cutover marker bound to that commit
        # (a Git Studio's marker must name a real baseline; lib/event_identity).
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fixture")
        marker = self.root / ".tropo" / "event-streams-v2.enabled"
        bound = json.loads(marker.read_text(encoding="utf-8"))
        bound["baseline_main_commit"] = self.git("rev-parse", "HEAD")
        marker.write_text(json.dumps(bound, indent=2) + "\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "bind the marker")
        head = self.git("rev-parse", "HEAD")
        commit = [{"ref": "HEAD", "commit": head}]
        paths = {}
        for uid in ("9h000011", "9h000012"):
            self.task(uid)
            paths[uid] = self.receipt(uid, looked_at=commit)
            self.recorded(uid, paths[uid])
        self.close("9h000011", "--verdicts", str(paths["9h000011"]))
        self.assertEqual(self.section("9h000011")["checks"]["outcome"], "checked")
        self.result.write_text("moved on\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "moved")
        self.close("9h000012", "--verdicts", str(paths["9h000012"]))
        self.assertAllUnchecked("9h000012", "looked_at 'HEAD' is commit")

    def test_receipt_line_defects(self):
        good = {"n": 2, "verdict": "pass", "evidence": "ran it", "reason": "OK"}
        third = {"n": 3, "verdict": "pass", "evidence": "board", "reason": "OK"}
        cases = (
            ("9h000021", [{"n": 1, "verdict": "pass", "reason": "trust me"}, good, third],
             {1: "a pass with no evidence"}),
            ("9h000022", [good, {**good, "verdict": "not_yet"}, {**good, "n": 1}, third],
             {1: "two verdicts for criteria [2]", 2: "two verdicts", 3: "two verdicts"}),
            ("9h000023", [{**good, "n": 1}, good, third, {**good, "n": 9}],
             {1: "criteria this task does not have: [9]", 3: "does not have"}),
        )
        for uid, verdicts, expect in cases:
            with self.subTest(uid=uid):
                self.task(uid)
                path = self.receipt(uid, verdicts)
                self.record(uid, path)              # refused for the receipt-wide defects
                self.close(uid, "--verdicts", str(path))
                lines = self.lines(uid)
                for n, words in expect.items():
                    self.assertEqual(lines[n]["verdict"], "unchecked", lines[n])
                    self.assertIn(words, lines[n]["why"])

    def test_an_unparseable_bus_line_leaves_the_review_unchecked(self):
        uid = "9h000031"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)
        corrupt = self.root / "vault" / "events" / "streams" / "badbadbadbadbad0.jsonl"
        corrupt.write_text('{"type": "tropo.message.sent", "data": \n', encoding="utf-8")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "the bus could not be read")


class LegacyReaders(_Checks):
    def test_readers_of_the_close_read_it_as_before(self):
        uid = "9e000001"
        self.task(uid)
        path = self.receipt(uid)
        self.recorded(uid, path)

        def findings():
            done = self.studio.run("tropo-check-one.py", uid, "--vault-path", str(self.root))
            return sorted(line for line in done.stdout.splitlines() if line.startswith("["))

        before = findings()
        self.close(uid, "--verdicts", str(path), "--verifier", "bob", "--evidence", "e1")
        self.assertEqual(set(findings()) - set(before), set())
        closed_at = self.studio.front(uid)["closed_at"]
        (self.root / "seed.json").write_text(json.dumps(
            {"already_built_close_these": [f"{uid} — closed by the tool"]}), encoding="utf-8")
        done = self.studio.run("tropo-render-backlog-board.py", "--studio", str(self.root),
                               "--seed", "seed.json", "--out", "boards/backlog.html")
        self.assertEqual(done.returncode, 0, done.stderr)
        page = (self.root / "boards" / "backlog.html").read_text(encoding="utf-8")
        self.assertIn(f"{uid}</a> ({closed_at[:10]})", page)
        spec = importlib.util.spec_from_file_location(
            "task_checks_check_events", self.root / "vault" / "tools" / "tropo-check-events.py")
        reader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(reader)
        self.assertTrue(reader._renderable_body(self.studio.closed_events(uid)[0]["data"])
                        .startswith(f"{uid} closed done by carol (checks by bob: 3 pass"))


class AsTheBuiltBoxMeetsIt(_Checks):
    """Found walking a built box (talos-t137): a newly minted task has no owner, and recording a review refused it, so
    every line of the close landed unchecked. Every suite above gave its tasks an owner."""

    def test_a_checker_records_on_a_task_with_no_owner_and_the_close_passes(self):
        uid = "9h000001"
        self.task(uid, owner=None)
        path = self.receipt(uid)
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        self.assertEqual(self.section(uid)["checks"]["outcome"], "checked")

    def test_the_preview_names_the_checker_method_once(self):
        uid = "9h000002"
        self.task(uid, body="## Verification\n\n- command: the page renders\n")
        _digest, _round, shown = self.preview(uid)
        self.assertIn("1. [command] the page renders", shown.stdout)

    def test_a_close_with_no_review_warns_once_and_says_what_would_check_it(self):
        uid = "9h000003"
        self.task(uid)
        done = self.close(uid)
        said = [line for line in done.stderr.splitlines() if "checks:" in line]
        self.assertEqual(1, len([line for line in said if "unchecked" in line]), said)
        self.assertIn("--show-criteria", done.stderr)


class SecondSpellingsAndBorrowedWords(_Checks):
    """Second independent read: the door knows spellings the records do not, and a person's words approve one task."""

    def display_name(self, party: str, name: str) -> None:
        registry = self.root / ".tropo-studio" / "registries" / "agent-registry.yaml"
        registry.write_text(registry.read_text(encoding="utf-8") + f"  '{party}':\n    name: {name}\n    type: agent\n",
                            encoding="utf-8")

    def test_the_closer_under_the_registrys_name_for_her_is_still_the_closer(self):
        self.display_name("cccc1111", "Carol Display")      # carol's own party, as the registry spells it
        uid = "9i000001"
        self.task(uid)
        path = self.receipt(uid, checker="Carol Display")
        self.record(uid, path, "Carol Display")
        self.close(uid, "--verdicts", str(path))
        self.assertAllUnchecked(uid, "who did the work")

    def test_a_persons_words_about_another_task_do_not_approve_this_one(self):
        uid = "9i000002"
        body = "## Verification\n\n- person: Pat approves the wording\n"
        said = self.studio.emit("--type", "tropo.message.sent", "--data",
                                json.dumps({"from": "bob", "work": "ffff0000",
                                            "body": "Pat Human said: approved (about task ffff0000)"}),
                                as_="bob")["event_uid"]
        self.task(uid, body=body)
        path = self.receipt(uid, [{"n": 1, "verdict": "pass", "evidence": "their message", "reason": "approved",
                                   "person": "e1e10001", "words": "approved", "said_in": said}])
        self.recorded(uid, path)
        self.close(uid, "--verdicts", str(path))
        line = self.lines(uid)[1]
        self.assertEqual(line["verdict"], "unchecked")
        self.assertIn(f"is not about task {uid}", line["why"])


class AFreshlyMintedTaskHasNoCriteria(unittest.TestCase):
    """The mint template fills Verification with HTML comments. Reading them as a criterion put the template's own
    instructions on the closed record (found on the first real task after item 9 landed)."""

    TOOLS = Path(__file__).resolve().parents[1]

    def read(self, section: str) -> dict:
        import sys
        sys.path.insert(0, str(self.TOOLS))
        from lib import task_checks
        return task_checks.read_criteria("## Intent\n\nx\n\n## Verification\n" + section)

    def test_the_real_mint_template_is_a_placeholder_not_a_criterion(self):
        template = (self.TOOLS.parent / "capsules" / "templates" / "task.template.md").read_text(encoding="utf-8")
        section = template.split("\n## Verification\n", 1)[1].split("\n## ", 1)[0]
        self.assertIn("<!--", section, "premise: the template fills the section with comments")
        crit = self.read(section)
        self.assertEqual(("placeholder", []), (crit["kind"], crit["criteria"]), crit)

    def test_a_comment_inside_a_criterion_is_part_of_it(self):
        crit = self.read("<!-- REQUIRED: observable acceptance criteria -->\n\n"
                         "- the page keeps its <!-- tropo:local-board --> marker\n")
        self.assertEqual("list", crit["kind"])
        self.assertEqual(["the page keeps its <!-- tropo:local-board --> marker"],
                         [c["text"] for c in crit["criteria"]])


if __name__ == "__main__":
    unittest.main()
