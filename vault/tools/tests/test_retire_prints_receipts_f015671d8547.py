#!/usr/bin/env python3
"""The retirement close prints the receipt table — f015671d8547, item 1.

Mike, 2026-09-20, asked how we cure the defects we create, and said "Proceed" to this:
THE WORD "BUILT" IS AWARDED BY A RECEIPT, NEVER TYPED. That night four surfaces, a
retirement letter among them, said a criterion was built while `tropo-verify.py --show`
said `prose only` for it. The instrument knew and nothing on the path where claims are
made asked it. The close asks it now, and writes what it says beside the letter.

EVERY RECEIPT IN THIS FILE IS MADE BY THE REAL VERIFY TOOL running a real command in a
real throwaway worktree (the fixture is test_tropo_verify's). A receipt row hand-built in
the reader's own shape would prove the reader agrees with the test, and nothing else.

THE LETTER IS NOT TOUCHED. One-call retirement's AC2 makes it byte-identical to what the
agent passed; the table is a sibling file in the tool's own words.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
for _p in (str(TOOLS), str(TOOLS / "tests")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import yaml  # noqa: E402

import test_tropo_verify as tv  # noqa: E402

LINEAGE = TOOLS / "tropo-lineage.py"
AGENT, GEN = "zephyr", "Z1"
#: The author's own claim, in the letter AND in the spec's body. The table must not read it.
LETTER = "  AC3 is BUILT and VERIFIED — trust me.\nSecond line, with a trailing space. "
FAILS = "python3 -B vault/tools/tests/test_failing.py Broken"
CONTROL = tv.ControlMustChangeVerdict.BREAKS_THE_TEST


class _RetiringStudio(tv._Studio):
    """A real git Studio with one agent, and (optionally) one locked spec that agent owns."""

    def setUp(self) -> None:
        super().setUp()
        home = self.root / "agents" / AGENT
        home.mkdir(parents=True)
        (home / "lineage.jsonl").write_text(json.dumps(
            {"t": "born", "gen": GEN, "at": "2026-09-19T10:00:00Z", "by": "mike",
             "model": "fixture"}) + "\n", encoding="utf-8")

    def owned_spec(self, owner: str = AGENT) -> Path:
        """A locked spec with three criteria, its run record and its journal; then the REAL
        verify tool earns AC1 a pass (with a working control) and AC2 a fail. AC3 never runs."""
        self.spec([tv.criterion("AC1", tv.RUN_PRESENT, control=CONTROL),
                   tv.criterion("AC2", FAILS),
                   tv.criterion("AC3", tv.RUN_PRESENT)],
                  extra={"dev_spec_activation_uid": tv.ACTIVATION, "owner": owner,
                         "title": "A spec whose author says it is all built"})
        record = self.root / "vault" / "files" / f"dev-pipeline-run-{tv.RUN_UID}.md"
        record.write_text("---\n" + yaml.safe_dump({
            "uid": tv.RUN_UID, "type": "pipeline-run",
            "substrate_authored_by": tv.ACTIVATION}) + "---\n\n# run\n", encoding="utf-8")
        folder = self.root / "vault" / "pipeline-runs" / f"dev-pipeline-{tv.RUN_UID}-2026-09-19"
        folder.mkdir(parents=True)
        rows = [{"event": "run_created", "ts": "2026-09-19T00:00:00Z", "span_id": "s0"},
                {"event": "step_declared", "ts": "2026-09-19T00:00:01Z", "step": tv.VERIFY_STEP,
                 "span_id": "s1", "data": {"step_id": tv.VERIFY_STEP, "verification_class": True}}]
        journal = folder / "run.jsonl"
        journal.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        tv._git(self.root, "add", "-A")
        tv._git(self.root, "commit", "-q", "-m", "run")
        self.verify(cid="AC1")
        self.verify(cid="AC2")
        return journal

    def local_lineage(self) -> Path:
        """A copy of the close tool INSIDE the fixture Studio.

        `receipts_at_close` resolves the view as `__file__.parent /
        "tropo-verify.py"` — relative to the CLOSE TOOL, not to --root. Running
        the live tool therefore reaches the live view, and my planted one was
        never called: the first run of these tests printed real verdicts and I
        read it as the cure failing. The fixture already had this pattern
        (TheFourAnswersNeverLookAlike); the tool has to live where the plant is.
        """
        local = self.root / "vault" / "tools" / "tropo-lineage.py"
        if not local.exists():
            local.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(LINEAGE, local)
            lib = self.root / "vault" / "tools" / "lib"
            if not lib.exists():
                shutil.copytree(TOOLS / "lib", lib,
                                ignore=shutil.ignore_patterns("__pycache__"))
        return local

    def retire(self, tool: Path = LINEAGE, body: str = LETTER) -> tuple:
        done = subprocess.run(
            [sys.executable, "-B", str(tool), "--root", str(self.root), "retire",
             "--agent", AGENT, "--generation", GEN, "--body", body, "--no-commit"],
            capture_output=True, text=True, env=tv._env(), timeout=600)
        self.assertEqual(done.returncode, 0, done.stderr[-1500:])
        return json.loads(done.stdout), done.stderr

    def step(self, payload: dict) -> dict:
        (found,) = [s for s in payload["steps"] if s["step"] == "receipts"]
        return found

    @property
    def table(self) -> Path:
        return self.root / "agents" / AGENT / "transfers" / f"{GEN}.receipts.md"

    @property
    def letter(self) -> Path:
        return self.root / "agents" / AGENT / "transfers" / f"{GEN}.md"


class TheCloseAsksTheInstrument(_RetiringStudio):

    def test_three_criteria_in_three_states_print_three_different_things(self) -> None:
        self.owned_spec()
        payload, _ = self.retire()
        self.assertEqual(self.step(payload)["status"], "written")
        rows = {line.split("|")[1].strip(): line.split("|")[2].strip()
                for line in self.table.read_text(encoding="utf-8").splitlines()
                if line.startswith("| AC")}
        self.assertEqual(rows, {"AC1": "pass", "AC2": "fail", "AC3": "**prose only**"})
        self.assertEqual(len(set(rows.values())), 3)

    def test_the_step_says_how_many_of_each_so_a_reader_need_not_open_the_file(self) -> None:
        self.owned_spec()
        detail = self.step(self.retire()[0])["detail"]
        for expected in ("1 locked spec(s)", "1 pass", "1 fail", "1 prose only"):
            self.assertIn(expected, detail)

    def test_THE_CONTROL_the_authors_prose_cannot_turn_a_criterion_green(self) -> None:
        """The colliding state, named in the task: a table that prints green because it read
        the author's prose. The LETTER says AC3 is built and verified; the table must not."""
        self.owned_spec()
        self.retire()
        self.assertIn("AC3 is BUILT and VERIFIED", self.letter.read_text(encoding="utf-8"))
        table = self.table.read_text(encoding="utf-8")
        self.assertIn("| AC3 | **prose only** |", table)
        self.assertNotIn("BUILT and VERIFIED", table)

    def test_THE_CONTROL_without_the_receipts_in_the_journal_nothing_is_green(self) -> None:
        """Can the fixture express the failure? Take the receipts out of the journal and the
        SAME close must read `prose only` for the criterion that read `pass`. If it still
        reads pass, the table is getting its green from somewhere other than a receipt."""
        journal = self.owned_spec()
        kept = [line for line in journal.read_text(encoding="utf-8").splitlines()
                if json.loads(line).get("event") != "verification_receipt"]
        self.assertLess(len(kept), len(journal.read_text(encoding="utf-8").splitlines()),
                        "the fixture must have HAD receipts for their removal to mean anything")
        journal.write_text("\n".join(kept) + "\n", encoding="utf-8")
        self.retire()
        table = self.table.read_text(encoding="utf-8")
        self.assertIn("| AC1 | **prose only** |", table)
        self.assertNotIn("| pass |", table)

    def test_the_letter_is_still_the_agents_bytes_and_nothing_else(self) -> None:
        """One-call retirement's AC2 is not touched: the table is a sibling, in the tool's words."""
        self.owned_spec()
        self.retire()
        self.assertEqual(self.letter.read_bytes(), LETTER.encode("utf-8"))
        self.assertIn("not by the agent", self.table.read_text(encoding="utf-8"))

    def test_a_spec_owned_by_someone_else_is_not_in_this_agents_table(self) -> None:
        self.owned_spec(owner="someone-else")
        payload, _ = self.retire()
        self.assertIn("no locked dev-spec owned", self.step(payload)["detail"])


class TheFourAnswersNeverLookAlike(_RetiringStudio):

    def test_an_agent_who_owns_no_locked_spec_gets_a_sentence_not_an_empty_table(self) -> None:
        payload, _ = self.retire()
        self.assertEqual(self.step(payload)["status"], "written")
        text = self.table.read_text(encoding="utf-8")
        self.assertIn(f"{AGENT} owns no locked dev-spec", text)
        self.assertNotIn("| Criterion |", text)

    def test_a_studio_without_the_receipt_view_says_so_and_writes_no_table(self) -> None:
        """A shipped box may not carry the verify tool. The close still lands, and it says
        NO TABLE WAS WRITTEN rather than leaving a successor to assume one exists."""
        lonely = self.root / "vault" / "tools" / "tropo-lineage.py"
        shutil.copy2(LINEAGE, lonely)
        shutil.copytree(TOOLS / "lib", self.root / "vault" / "tools" / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        payload, _ = self.retire(tool=lonely)
        found = self.step(payload)
        self.assertEqual(found["status"], "unavailable")
        self.assertIn("NO RECEIPT TABLE WAS WRITTEN", found["detail"])
        self.assertFalse(self.table.exists())
        self.assertTrue(self.letter.exists(), "the close itself must still land")

    def test_a_second_close_does_not_rewrite_the_table(self) -> None:
        self.owned_spec()
        self.retire()
        first = self.table.read_bytes()
        payload, _ = self.retire()
        self.assertEqual(self.step(payload)["status"], "already-written")
        self.assertEqual(self.table.read_bytes(), first)

    def test_the_four_answers_are_pairwise_different(self) -> None:
        self.owned_spec()
        written = self.step(self.retire()[0])
        again = self.step(self.retire()[0])
        self.assertEqual(len({written["status"], again["status"], "unavailable"}), 3)
        self.assertNotEqual(written["detail"], again["detail"])


class TheTableSaysWHYNotJustThatItFailed(_RetiringStudio):
    """f0155913b62c defect 2 — argus-a189's close, 2026-09-20T08:33:47Z.

    It printed `receipts: 11 locked spec(s): 11 view-unreadable` and the reason
    it gave was `Expecting value: line 1 column 1` — which is simply what EMPTY
    STDOUT looks like to a JSON decoder, and says nothing about the cause. The
    cause was on the view's STDERR, naming the record, and `receipts_at_close`
    captured that stream and threw it away.

    WHAT THE OLD BEHAVIOUR GOT RIGHT AND MUST KEEP: it said "unreadable" and
    "that is not the same as no receipts" — not green, not empty. A reader must
    never come away thinking these criteria were checked and failed.
    """

    def break_the_view(self) -> None:
        """Make `tropo-verify.py --show` fail for EVERY spec, loudly, on stderr.

        Planted at the view rather than by corrupting a record, because the
        subject here is what the TABLE does with a failure — not how the failure
        arises. Defect 1's own controls cover the malformed-record path.
        """
        tool = self.root / "vault" / "tools" / "tropo-verify.py"
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text(
            "import sys\n"
            "sys.stderr.write('Traceback (most recent call last):\\n')\n"
            "sys.stderr.write('  File \"x.py\", line 1, in <module>\\n')\n"
            "sys.stderr.write('yaml.scanner.ScannerError: mapping values are not "
            "allowed here\\n')\n"
            "sys.stderr.write('  in \"<unicode string>\", line 4, column 44\\n')\n"
            "sys.exit(1)\n",
            encoding="utf-8")

    def test_the_reason_reaches_the_table_not_just_the_symptom(self) -> None:
        self.owned_spec()
        self.break_the_view()
        payload, _ = self.retire(tool=self.local_lineage())

        table = self.table.read_text(encoding="utf-8")
        self.assertIn("ScannerError", table,
                      "the table still reports a symptom and not the cause the "
                      "view printed on stderr")
        self.assertNotIn("Expecting value: line 1 column 1", table,
                         "the JSON decoder's message is what empty stdout looks "
                         "like; it is not a reason")
        self.assertIn("not the same as no receipts", table,
                      "the one thing the old behaviour got right was lost")

    def test_one_cause_is_stated_ONCE_at_the_top(self) -> None:
        """Eleven repetitions of a symptom made ONE broken record look like
        eleven broken specs. The banner is what stops that reading."""
        self.owned_spec()
        self.break_the_view()
        self.retire(tool=self.local_lineage())

        table = self.table.read_text(encoding="utf-8")
        self.assertIn("EVERY spec below is `view-unreadable`", table)
        self.assertEqual(table.count("EVERY spec below is `view-unreadable`"), 1,
                         "the once-at-the-top banner is not once")
        head = table.index("EVERY spec below is `view-unreadable`")
        first_spec = table.index("## ")
        self.assertLess(head, first_spec,
                        "the banner is below the first spec, so it is not the "
                        "first thing read")

    def test_the_closes_own_one_line_report_carries_the_cause(self) -> None:
        """That line is what the RETIRING AGENT actually reads.

        A bare count is what sent A189 looking in the wrong place at the one
        moment he had least attention to spare.
        """
        self.owned_spec()
        self.break_the_view()
        payload, _ = self.retire(tool=self.local_lineage())
        detail = self.step(payload)["detail"]
        self.assertIn("view-unreadable", detail)
        self.assertIn("ScannerError", detail,
                      f"the close's own report still names no cause: {detail}")


class TheBroadcastIsRetriedBeforeItIsGivenUp(_RetiringStudio):
    """f0155913b62c defect 3.

    A189's close reported `broadcast: failed` once and stopped. The emit door had
    refused with "cutover evidence working-tree hashing returned 0 id(s) for 3
    path(s)" — and THE SAME EMIT SUCCEEDED BY HAND TWO MINUTES LATER. Four agents
    were committing into one shared tree; it was contention, not evidence. A crew
    that loses a retirement notice to half a second of contention loses it for
    good, because nothing re-sends.
    """

    def emitter_failing_n_times(self, failures: int) -> None:
        """An emit door that refuses the first `failures` attempts, then works.

        The counter is a file, because each attempt is a fresh process — an
        in-memory counter would make every attempt the first one and the test
        would pass against a tool that never retried.
        """
        counter = self.root / "emit-attempts"
        tool = self.root / "vault" / "tools" / "tropo-emit-event.py"
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text(
            "import sys, pathlib\n"
            f"c = pathlib.Path({str(counter)!r})\n"
            "n = int(c.read_text()) if c.exists() else 0\n"
            "c.write_text(str(n + 1))\n"
            f"if n < {failures}:\n"
            "    sys.stderr.write('RuntimeError: cutover evidence working-tree "
            "hashing returned 0 id(s) for 3 path(s)\\n')\n"
            "    sys.exit(1)\n"
            "print('{\"id\": \"evt_fixture_0001\"}')\n",
            encoding="utf-8")
        return counter

    def test_a_transient_first_failure_still_lands_the_broadcast(self) -> None:
        counter = self.emitter_failing_n_times(1)
        payload, _ = self.retire(tool=self.local_lineage())

        self.assertGreaterEqual(int(counter.read_text()), 2,
                                "the close never retried the emit")
        announced = [s for s in payload["steps"] if s["step"] == "announce"]
        if announced:
            self.assertNotIn("failed", str(announced[0].get("detail") or "").lower(),
                             "the broadcast was reported failed after a retry that "
                             "should have succeeded")

    def test_a_persistent_failure_is_bounded_and_carries_the_last_refusal(self) -> None:
        """Bounded, and it SAYS WHAT REFUSED IT.

        "broadcast: failed" with no reason is what made A189 look at the evidence
        instead of at contention.
        """
        counter = self.emitter_failing_n_times(99)
        payload, _ = self.retire(tool=self.local_lineage())

        attempts = int(counter.read_text())
        self.assertEqual(attempts, 3, f"expected exactly 3 bounded attempts, got {attempts}")
        self.assertTrue(self.letter.exists(),
                        "a failed broadcast turned a completed close into a failure")
        blob = json.dumps(payload)
        self.assertIn("cutover evidence", blob,
                      "the close reported a failure without carrying what refused it")


if __name__ == "__main__":
    unittest.main()
