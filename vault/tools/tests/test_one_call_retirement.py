#!/usr/bin/env python3
"""One-call retirement (dev-spec f015aaec5748) — the close, absorbed.

THE PRINCIPLE EVERY CASE HERE DEFENDS: **the tool owns the mechanics, the agent
owns the words.** Every text the tool writes is passed to it verbatim and never
generated, summarised or rephrased. `VerbatimTexts` is the spec's declared
central claim — *"THIS IS THE CRITERION TO FAIL THE BUILD ON; a tool that tidies
an agent's words has crossed the line this spec is built around."*

THE FIXTURES CARRY THE CHARACTERS THAT ACTUALLY BROKE A REAL CLOSE. T80's call
16 died on an apostrophe under zsh. So the letter, the status note, the memo and
the log all carry an apostrophe, an em-dash and an embedded newline, in every
case, and equality is asserted on bytes rather than on "contains".

Class names are the spec's own: each acceptance criterion names
`python3 -B vault/tools/tests/test_one_call_retirement.py <ClassName> -v`, so
the classes below are the verify commands' interface and renaming one breaks a
locked criterion.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "vault" / "tools"
sys.path.insert(0, str(TOOLS))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


LINEAGE = TOOLS / "tropo-lineage.py"
DRIVER = _load("retire_driver_under_test", TOOLS / "tropo-retire-driver.py")

#: The characters that have actually cost this Studio a close, AND the
#: whitespace that makes half the control fire.
#:
#: metis-g141 proved by isolation that the first version of this fixture left
#: `.strip()` INERT: the text carried an apostrophe, a UTF-8 dash and a newline
#: — the encoding hazards — and no leading or trailing whitespace at all, so a
#: control that stripped and capitalised was only ever being caught by the
#: capitalise. Half a control that reads as a whole one is worse than none,
#: because it certifies a mechanism nothing exercises.
#:
#: The leading and trailing spaces are therefore LOAD-BEARING. A tidy-up that
#: removes them from this literal silently disarms half of AC2's control.
APOSTROPHE_DASH_NEWLINE = "  Mike's word — two sentences.\nAnd a second line.  "


class ScratchStudio(unittest.TestCase):
    """A Studio with a lineage, an agent home and nothing else assumed.

    Deliberately NOT a copy of the live Studio: AC7 is about what a SHIPPED box
    looks like — no crew brief, no Captain's Log, no observed session binding —
    and a fixture that quietly carried those would prove the opposite of what
    this suite claims.
    """

    AGENT = "zephyr"
    GEN = "Z1"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="one-call-")).resolve()
        self.root = self.tmp / "studio"
        for rel in (f"agents/{self.AGENT}", "vault/tools", "vault/agents"):
            (self.root / rel).mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        shutil.copy2(LINEAGE, self.root / "vault" / "tools" / LINEAGE.name)
        if (TOOLS / "lib").is_dir():
            shutil.copytree(TOOLS / "lib", self.root / "vault" / "tools" / "lib",
                            dirs_exist_ok=True)
        self.lineage = self.root / "agents" / self.AGENT / "lineage.jsonl"
        self.lineage.write_text(json.dumps(
            {"t": "born", "gen": self.GEN, "at": "2026-09-19T10:00:00Z",
             "by": "mike", "model": "fixture"}) + "\n", encoding="utf-8")

    # -- helpers ---------------------------------------------------------- #
    def retire(self, *extra: str, gen: str | None = None, expect_rc: int = 0):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        done = subprocess.run(
            [sys.executable, "-B", str(self.root / "vault" / "tools" / LINEAGE.name),
             "retire", "--agent", self.AGENT, "--generation", gen or self.GEN, *extra],
            cwd=str(self.root), capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(done.returncode, expect_rc,
                         f"unexpected rc\nstdout:{done.stdout}\nstderr:{done.stderr}")
        payload = json.loads(done.stdout) if done.stdout.strip() else {}
        return payload, done.stderr

    def last_row(self) -> dict:
        rows = [json.loads(l) for l in self.lineage.read_text().splitlines() if l.strip()]
        return rows[-1]

    def write_entry(self, uid: str, generation: str, notes: str = "existing note") -> Path:
        (self.root / "agents" / self.AGENT / f"{self.AGENT}-activation.md").write_text(
            f"---\nagent: {self.AGENT}\nagent_uid: {uid}\n---\n", encoding="utf-8")
        entry = self.root / "vault" / "agents" / f"{uid}.md"
        entry.write_text(
            f"---\nuid: {uid}\nagent: {self.AGENT}\ngeneration: {generation}\n"
            f"status: active\n---\n\n## §Status-Notes\n\n{notes}\n", encoding="utf-8")
        return entry


class VerbatimTexts(ScratchStudio):
    """AC2 — THE CRITERION TO FAIL THE BUILD ON.

    Every text the agent passes appears at its destination byte-identical. The
    tool never generates, summarises or rephrases. A reviewer should treat any
    string this tool composes on the agent's behalf as a defect.
    """

    def test_the_letter_is_byte_identical(self) -> None:
        self.retire("--body", APOSTROPHE_DASH_NEWLINE)
        placed = self.root / "agents" / self.AGENT / "transfers" / f"{self.GEN}.md"
        self.assertEqual(placed.read_text(encoding="utf-8"), APOSTROPHE_DASH_NEWLINE)

    def test_the_memo_is_byte_identical_inside_a_named_envelope(self) -> None:
        self.retire("--body", "x", "--memo", APOSTROPHE_DASH_NEWLINE)
        log = (self.root / "agents" / self.AGENT / ".tropo-capsule" / "memory"
               / "agent-memories.jsonl")
        row = [json.loads(l) for l in log.read_text().splitlines() if l.strip()][-1]
        self.assertEqual(row["note"], APOSTROPHE_DASH_NEWLINE)
        # The envelope is the tool's, named by the spec so it cannot drift into
        # the four different hand-written shapes one agent's file already holds.
        # `close` is the close's marker on the line (f0154b0493ed, its memo reconciler).
        self.assertEqual(sorted(row), ["close", "generation", "kind", "note", "ts"])
        self.assertEqual(row["generation"], self.GEN)

    def test_the_captains_log_is_byte_identical(self) -> None:
        self.retire("--body", "x", "--log", APOSTROPHE_DASH_NEWLINE)
        body = (self.root / "library" / "captains-log.md").read_text(encoding="utf-8")
        self.assertIn(APOSTROPHE_DASH_NEWLINE, body)

    def test_the_status_note_is_byte_identical_in_the_entry(self) -> None:
        entry = self.write_entry("aaaa0001", self.GEN)
        self.retire("--body", "x", "--status-note", APOSTROPHE_DASH_NEWLINE)
        self.assertIn(APOSTROPHE_DASH_NEWLINE, entry.read_text(encoding="utf-8"))

    def test_THE_CONTROL_an_existing_note_is_never_removed(self) -> None:
        """Amendment 3. The playbook says historical notes age out "through the
        existing archive practice"; metis-g137 searched and found no such
        practice exists — only the phrase. A tool that deletes authored text
        with no named home for it destroys substrate, and it is another agent's
        voice. APPEND ONLY."""
        entry = self.write_entry("aaaa0001", self.GEN, notes="**Z0 — an older note.**")
        self.retire("--body", "x", "--status-note", "**Z1 — the new one.**")
        body = entry.read_text(encoding="utf-8")
        self.assertIn("**Z0 — an older note.**", body, "an existing note was removed")
        self.assertIn("**Z1 — the new one.**", body)


class ChecklistDebt(ScratchStudio):
    """AC3 / Q3 — the most important of the four rulings.

    An omitted flag is RECORDED, never silently dropped. Without this the tool
    converts a recorded skip into a silent one, building the defect family the
    spec exists to close inside the tool meant to close it.
    """

    def test_omitted_flags_land_on_the_row(self) -> None:
        payload, _ = self.retire("--body", "x")
        self.assertEqual(
            payload["close_debt"],
            {"status-note": "omitted", "memo": "omitted", "log": "omitted"})
        self.assertEqual(self.last_row()["close_debt"]["log"], "omitted")

    def test_THE_CONTROL_the_same_close_WITH_the_flags_carries_no_debt(self) -> None:
        """The spec's declared control: "the same close WITH --status-note
        produces a row carrying no debt marker. If both rows look alike, Q3 is
        not built." """
        self.write_entry("aaaa0001", self.GEN)
        payload, _ = self.retire("--body", "x", "--status-note", "n",
                                 "--memo", "m", "--log", "l")
        self.assertEqual(payload["close_debt"], {})
        self.assertNotIn("close_debt", self.last_row())

    def test_partial_debt_names_only_what_was_omitted(self) -> None:
        payload, _ = self.retire("--body", "x", "--memo", "m")
        self.assertEqual(sorted(payload["close_debt"]), ["log", "status-note"])


class LoudSwallow(ScratchStudio):
    """AC4 — BOTH halves required.

    The broadcast can never block a close, AND a failure is loud. tropo-archive
    passed the first half and failed the second for 2,233 archives: it printed
    [DONE] every time and landed zero events.
    """

    def _emitter(self, body: str) -> None:
        tool = self.root / "vault" / "tools" / "tropo-emit-event.py"
        tool.write_text(body, encoding="utf-8")

    def test_an_emitter_that_fails_does_not_block_the_close(self) -> None:
        self._emitter("import sys\nsys.exit(3)\n")
        payload, stderr = self.retire("--body", "x")
        self.assertFalse(payload["already_retired"])
        self.assertEqual(self.last_row()["t"], "retired", "the close did not land")

    def test_an_emitter_that_fails_is_LOUD(self) -> None:
        self._emitter("import sys\nsys.exit(3)\n")
        _, stderr = self.retire("--body", "x")
        self.assertIn("broadcast", stderr.lower())
        self.assertRegex(stderr, r"(?i)fail|could not")

    def test_A_MISSING_EMITTER_IS_NOT_REPORTED_AS_SENT(self) -> None:
        """The half that caught the author out during the build.

        `announce()` returns None both when it emitted AND when the emitter
        file is absent, so the first version of this step inferred an event
        from silence and printed `broadcast: emitted` in a Studio that had no
        emitter at all. That is the archive defect exactly, reproduced inside
        the build meant to close it.
        """
        self.assertFalse((self.root / "vault" / "tools" / "tropo-emit-event.py").exists())
        payload, stderr = self.retire("--body", "x")
        broadcast = [s for s in payload["steps"] if s["step"] == "broadcast"][0]
        self.assertEqual(broadcast["status"], "absent")
        self.assertIn("NO EVENT WAS SENT", broadcast["detail"])

    def test_a_working_emitter_reports_emitted_and_warns_about_nothing(self) -> None:
        self._emitter("import sys\nsys.exit(0)\n")
        payload, _ = self.retire("--body", "x")
        broadcast = [s for s in payload["steps"] if s["step"] == "broadcast"][0]
        self.assertEqual(broadcast["status"], "emitted")


class SharedTreeGit(ScratchStudio):
    """AC5 / Q1 — pathspec only, never -a, never force, fast-forward only.

    Four agents shared one tree the night this was built. `-a` would sweep a
    collaborator's uncommitted work into a retirement commit.
    """

    def _git(self, *args: str):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(["git", *args], cwd=str(self.root),
                              capture_output=True, text=True, env=env)

    def _init_repo(self) -> None:
        for cmd in (("init", "-q", "-b", "main", "."), ("config", "user.email", "t@t"),
                    ("config", "user.name", "t")):
            self._git(*cmd)
        (self.root / "seed.txt").write_text("seed\n", encoding="utf-8")
        self._git("add", "seed.txt")
        self._git("commit", "-qm", "seed")

    def test_a_collaborators_dirty_file_is_NOT_committed(self) -> None:
        self._init_repo()
        someone_else = self.root / "collaborator-work.txt"
        someone_else.write_text("another agent is mid-edit\n", encoding="utf-8")
        self.retire("--body", "x")
        status = self._git("status", "--porcelain", "--", "collaborator-work.txt").stdout
        self.assertTrue(status.strip(),
                        "a collaborator's uncommitted file was swept into the close")

    def test_the_close_commits_its_own_paths(self) -> None:
        self._init_repo()
        self.retire("--body", "x")
        tracked = self._git("log", "-1", "--name-only", "--format=").stdout
        self.assertIn("lineage.jsonl", tracked)

    def test_no_repository_is_not_a_failure(self) -> None:
        """A plain-files Studio is a real shipped shape."""
        payload, _ = self.retire("--body", "x")
        commit = [s for s in payload["steps"] if s["step"] == "commit"][0]
        self.assertEqual(commit["status"], "absent")
        self.assertEqual(self.last_row()["t"], "retired")


class UngatedClose(ScratchStudio):
    """AC6 — no input causes the tool to refuse a close.

    "If any input causes a refusal, the build is rejected." A dead session
    cannot come back to finish a ceremony that refused it.
    """

    def test_every_flag_omitted_still_closes(self) -> None:
        self.retire()
        self.assertEqual(self.last_row()["t"], "retired")

    def test_an_unwritable_captains_log_still_closes(self) -> None:
        log = self.root / "library"
        log.mkdir(parents=True, exist_ok=True)
        (log / "captains-log.md").write_text("x", encoding="utf-8")
        os.chmod(log / "captains-log.md", 0o400)
        self.addCleanup(os.chmod, log / "captains-log.md", 0o600)
        payload, _ = self.retire("--body", "x", "--log", "cannot be written")
        self.assertEqual(self.last_row()["t"], "retired")

    def test_a_broken_entry_still_closes(self) -> None:
        self.write_entry("aaaa0001", self.GEN)
        (self.root / "vault" / "agents" / "aaaa0001.md").write_text(
            "not frontmatter at all", encoding="utf-8")
        self.retire("--body", "x", "--status-note", "n")
        self.assertEqual(self.last_row()["t"], "retired")


class ShippedBox(ScratchStudio):
    """AC7 — no crew brief, no Captain's Log, no observed session binding.

    Step 6's own history is why this exists: a required step that could not
    pass in the shipped product made every customer's first retirement read
    OPEN forever.
    """

    def test_no_crew_brief_is_absent_not_failed(self) -> None:
        payload, _ = self.retire("--body", "x")
        brief = [s for s in payload["steps"] if s["step"] == "crew-brief"][0]
        self.assertEqual(brief["status"], "absent")
        self.assertNotEqual(brief["status"], "failed")

    def test_the_captains_log_file_is_created_on_first_use(self) -> None:
        log = self.root / "library" / "captains-log.md"
        self.assertFalse(log.exists())
        self.retire("--body", "x", "--log", "the first line any agent ever wrote here")
        self.assertTrue(log.is_file())
        self.assertIn("the first line any agent ever wrote here",
                      log.read_text(encoding="utf-8"))

    def test_the_close_completes_with_nothing_but_a_lineage_file(self) -> None:
        payload, _ = self.retire("--body", "x")
        self.assertEqual(self.last_row()["t"], "retired")
        self.assertFalse(payload["already_retired"])
        for step in payload["steps"]:
            self.assertNotEqual(step["status"], "failed",
                                f"{step['step']} failed in a shipped-box Studio")


class SuccessorOwnsEntry(ScratchStudio):
    """AC9 / amendment 2 — a late close leaves the entry byte-identical.

    Late closes are real: metis-g137 wrote this amendment while her own
    predecessor was still answering questions after she was born.
    """

    def test_the_entry_is_byte_identical(self) -> None:
        entry = self.write_entry("aaaa0001", "Z9", notes="**Z9 — the successor's entry.**")
        before = entry.read_bytes()
        self.retire("--body", "x", "--status-note", "**Z1 — a late close.**")
        self.assertEqual(before, entry.read_bytes(),
                         "a successor's entry was modified by a late close")

    def test_the_note_is_carried_on_the_row_instead(self) -> None:
        self.write_entry("aaaa0001", "Z9")
        note = "**Z1 — a late close.**"
        self.retire("--body", "x", "--status-note", note)
        self.assertEqual(self.last_row().get("status_note"), note,
                         "the note was neither written to the entry nor carried on the row")

    def test_the_tool_says_so_in_one_line(self) -> None:
        self.write_entry("aaaa0001", "Z9")
        payload, stderr = self.retire("--body", "x", "--status-note", "n")
        step = [s for s in payload["steps"] if s["step"] == "status-note"][0]
        self.assertEqual(step["status"], "successor-owns-entry")
        self.assertIn("successor-owns-entry", stderr)

    def test_THE_CONTROL_when_the_entry_IS_this_generation_it_is_written(self) -> None:
        """Without this, the case above passes for a tool that never writes to
        an entry at all."""
        entry = self.write_entry("aaaa0001", self.GEN)
        before = entry.read_bytes()
        self.retire("--body", "x", "--status-note", "**Z1 — my own entry.**")
        self.assertNotEqual(before, entry.read_bytes(),
                            "the entry for this very generation was not written")


class RowAndDriverAgree(ScratchStudio):
    """AC10 / amendment 4 — the driver is a SECOND READER of the debt.

    The driver reaches its answer by observing the world; the row carries what
    the tool recorded. Two readers of one fact with nobody comparing them is
    this Studio's most expensive defect family.
    """

    def test_the_driver_reads_the_same_row_the_tool_wrote(self) -> None:
        self.retire("--body", "x")
        debt = DRIVER.read_close_debt(self.root, self.AGENT, self.GEN)
        self.assertEqual(sorted(debt), ["log", "memo", "status-note"])

    def test_a_clean_close_leaves_the_driver_nothing_to_report(self) -> None:
        self.write_entry("aaaa0001", self.GEN)
        self.retire("--body", "x", "--status-note", "n", "--memo", "m", "--log", "l")
        self.assertEqual(DRIVER.read_close_debt(self.root, self.AGENT, self.GEN), {})

    def test_THE_CONTROL_a_disagreement_is_REPORTED_not_resolved(self) -> None:
        """The row says a step was omitted and the driver observed it complete.

        That is real information — a late repair, or one of the two readers is
        wrong — and silently preferring either answer throws it away. This is
        the case the criterion exists for: made to agree, or made to say they
        do not.
        """
        self.retire("--body", "x")  # every flag omitted; row carries the debt
        observed = {"Captain's Log": {"status": "complete", "evidence": "written by hand later"}}
        verdict = DRIVER.compare_close_debt(self.root, self.AGENT, self.GEN, observed)
        self.assertEqual(verdict["status"], "DISAGREE")
        self.assertIn("log", verdict["evidence"])

    def test_agreement_says_so_plainly(self) -> None:
        self.retire("--body", "x")
        observed = {name: {"status": "open"} for name in DRIVER.CLOSE_DEBT_STEPS.values()}
        self.assertEqual(
            DRIVER.compare_close_debt(self.root, self.AGENT, self.GEN, observed)["status"],
            "agree")


class NoObserverBinding(ScratchStudio):
    """AC8 — `--generation` works where there is no observed session.

    T80's call 13 was REFUSED for exactly this, and the documentation
    under-described it: the flag binds ANY observer-less harness, not only a
    clone. A scratch Studio has no observer at all, which is why every case in
    this file exercises that path — this class asserts it rather than relying
    on it.
    """

    def test_an_explicit_generation_closes_without_an_observer(self) -> None:
        payload, _ = self.retire("--body", "x")
        self.assertEqual(payload["identity_basis"], "explicit-target")
        self.assertEqual(self.last_row()["t"], "retired")

    def test_the_named_generation_is_the_one_closed(self) -> None:
        """Never guess the newest generation. With two births on file, the
        generation named is the generation closed — the failure this flag
        exists to prevent is closing someone else's."""
        with self.lineage.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(
                {"t": "born", "gen": "Z2", "at": "2026-09-19T12:00:00Z",
                 "by": "mike", "model": "fixture"}) + "\n")
        payload, _ = self.retire("--body", "x", gen="Z1")
        self.assertEqual(payload["generation"], "Z1")
        self.assertEqual(payload["latest_generation"], "Z2",
                         "the newest generation should be reported, not closed")
        self.assertEqual(self.last_row()["gen"], "Z1")

    def test_a_successors_entry_is_untouched_by_the_late_close(self) -> None:
        entry = self.write_entry("aaaa0001", "Z2")
        with self.lineage.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(
                {"t": "born", "gen": "Z2", "at": "2026-09-19T12:00:00Z",
                 "by": "mike", "model": "fixture"}) + "\n")
        before = entry.read_bytes()
        self.retire("--body", "x", "--status-note", "late", gen="Z1")
        self.assertEqual(before, entry.read_bytes())


class OneInvocation(ScratchStudio):
    """AC1 — a complete close takes ONE invocation, against T80's measured 18."""

    def test_one_call_does_the_whole_close(self) -> None:
        self.write_entry("aaaa0001", self.GEN)
        payload, _ = self.retire(
            "--body", APOSTROPHE_DASH_NEWLINE,
            "--note", "one-line summary",
            "--status-note", "**Z1 — closed.**",
            "--memo", "a raw memory line",
            "--log", "a captain's log line")
        self.assertEqual(self.last_row()["t"], "retired")
        self.assertEqual(payload["close_debt"], {})
        done = {s["step"] for s in payload["steps"]}
        for step in ("preflight", "status-note", "memo", "captains-log",
                     "crew-brief", "broadcast"):
            self.assertIn(step, done, f"{step} did not run in the one call")


if __name__ == "__main__":
    unittest.main()
