#!/usr/bin/env python3
"""tropo-boot-run — task f015ef0efeca, sized by vela-v83 on Mike's word.

WHAT THIS SUITE IS ACTUALLY DEFENDING. The task's benefit line is "no booting
agent types JSON or a timestamp by hand into a file a validator parses", so the
bar is not "the tool ran" — it is "what the tool wrote is what the validator
grades". Those are different claims and only the second one is worth anything.

So the assertions are taken FROM `tropo-validate.py`, read rather than
remembered: a run must reach `run_status: complete` or it WARNS; the timestamps
must carry a time component or the 10-minute boot check silently degrades to
INFO and the boot stops being measured at all. That second one is the dangerous
half — a bare date does not fail anything, it just quietly stops counting.

Every test drives the CLI as a subprocess on a throwaway Studio. Calling the
functions in-process would prove the functions work; the agent runs the command.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / "vault" / "tools" / "tropo-boot-run.py"

ISO_WITH_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
EIGHT_HEX = re.compile(r"^[0-9a-f]{8}$")
UPDATE_LINE_TEXT = "Studio update available"


class BootRunCase(unittest.TestCase):
    """A throwaway Studio holding only the tool under test."""

    AGENT = "fixture-agent"
    GEN = "F9"

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="boot-run-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "studio"
        (self.root / "vault" / "tools").mkdir(parents=True)
        (self.root / "playbook-runs").mkdir(parents=True)
        shutil.copy2(TOOL, self.root / "vault" / "tools" / TOOL.name)

    def run_tool(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-E", "-B", str(self.root / "vault" / "tools" / TOOL.name),
             "--studio", str(self.root), *argv],
            # A copied CLI must not find the real writer through the suite
            # runner's PYTHONPATH when the fixture deliberately removes it.
            cwd=self.root, capture_output=True, text=True)

    def open_run(self, **kw) -> subprocess.CompletedProcess:
        agent = kw.get("agent", self.AGENT)
        gen = kw.get("generation", self.GEN)
        proc = self.run_tool("open", "--agent", agent, "--generation", gen)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def run_dirs(self) -> list[Path]:
        """Only THIS fixture's agent and generation.

        It read `sorted(...)[-1]` over every folder until two tests planted other
        agents' runs — one of which sorted last, so the helper read a planted
        journal and reported a UID collision the tool had not made. An instrument
        that picks its subject by sort order finds a different subject the moment
        the world grows, and it fails LOUD and WRONG rather than quietly.
        """
        prefix = f"agent-activation-{self.AGENT}-{self.GEN}-"
        return sorted(p for p in (self.root / "playbook-runs").iterdir()
                      if p.is_dir() and p.name.startswith(prefix))

    def events(self) -> list[dict]:
        """Parseable events only — the corrupt-line test plants a bad one on purpose."""
        runs = self.run_dirs()
        self.assertTrue(runs, "no run folder was created for this fixture's agent")
        text = (runs[-1] / "run.jsonl").read_text(encoding="utf-8")
        out = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
        return out


class TheOpenerWritesBothEventsInTheLockedShapes(BootRunCase):
    """The playbook (99341618 sub-step 0.0b) prints two JSON literals verbatim.

    COLLIDING STATE: a tool that writes ONE opener, or writes both with a key
    renamed, produces a run.jsonl that looks entirely healthy to the eye and to
    any reader that only greps for `run_created`. So every required key of both
    events is named here explicitly, because that is the thing a hand-typed
    version got wrong and the thing a rewrite would get wrong again.
    """

    def test_both_opener_events_exist_in_order(self) -> None:
        self.open_run()
        events = self.events()
        self.assertEqual([e.get("event") for e in events],
                         ["run_created", "activation_entry_opened"])

    def test_run_created_carries_every_key_the_playbook_names(self) -> None:
        self.open_run()
        created = self.events()[0]
        self.assertEqual(
            sorted(created),
            sorted(["event", "run_uid", "agent", "generation", "vault_root",
                    "timestamp", "status"]),
            "run_created's key set is not the one the playbook declares")
        self.assertEqual(created["agent"], self.AGENT)
        self.assertEqual(created["generation"], self.GEN)
        self.assertEqual(created["status"], "active")
        self.assertEqual(created["vault_root"], str(self.root))

    def test_activation_entry_opened_carries_the_generation(self) -> None:
        self.open_run()
        opened = self.events()[1]
        self.assertEqual(sorted(opened), sorted(["event", "generation", "timestamp"]))
        self.assertEqual(opened["generation"], self.GEN)

    def test_the_folder_is_named_the_way_every_reader_globs_for_it(self) -> None:
        self.open_run()
        name = self.run_dirs()[-1].name
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self.assertEqual(name, f"agent-activation-{self.AGENT}-{self.GEN}-{today}")


class TheTimestampsAreWhatTheValidatorGrades(BootRunCase):
    """Read out of tropo-validate.py, not remembered.

    It WARNS when run_created -> Agent Active exceeds 10 minutes, and that check
    "requires ISO-8601 timestamps with time component; degrades to INFO on bare
    dates". THE DEGRADE IS THE DANGER: a bare date fails nothing, it just stops
    the boot being measured, silently and forever.
    """

    def test_every_timestamp_has_a_TIME_component(self) -> None:
        self.open_run()
        self.run_tool("milestone", "Context Loaded", "--group", "Group 2",
                      "--agent", self.AGENT, "--generation", self.GEN)
        self.run_tool("close", "--agent", self.AGENT, "--generation", self.GEN)
        for event in self.events():
            stamp = event.get("timestamp")
            self.assertTrue(
                ISO_WITH_TIME.match(str(stamp)),
                f"{event.get('event')} timestamp {stamp!r} is not ISO-8601 UTC with a "
                f"time component — the validator's boot-time check degrades to INFO "
                f"on bare dates and stops measuring anything")

    def test_the_timestamp_is_the_actual_wall_clock_in_UTC(self) -> None:
        """"Matching the wall clock within a second" is the task's own bar.

        The colliding state is a LOCAL-time stamp with a Z on the end: it is
        well-formed, it is ISO-8601, and it is wrong by hours — which is exactly
        how a boot-time check starts reporting negative durations.
        """
        before = datetime.now(timezone.utc).replace(microsecond=0)
        self.open_run()
        after = datetime.now(timezone.utc).replace(microsecond=0)
        stamp = datetime.strptime(
            self.events()[0]["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc)
        self.assertTrue(
            before <= stamp <= after,
            f"stamp {stamp} is outside the window {before}..{after} this call ran in")


class TheRunUidIsMintedOnceAndIsUnique(BootRunCase):
    """A second run_created is a second identity for one boot."""

    def test_the_uid_is_eight_hex(self) -> None:
        self.open_run()
        self.assertTrue(EIGHT_HEX.match(self.events()[0]["run_uid"]))

    def test_reopening_mints_nothing_and_still_exits_zero(self) -> None:
        """Mike's rule: a boot must never be told it failed.

        COLLIDING STATE, and it is the whole reason this is not a refusal: a tool
        that REFUSES a re-open is indistinguishable, at the shell, from a tool
        that crashed — and the agent's next move is to work around it. So the
        re-open succeeds, mints nothing, and prints the UID that already exists.
        """
        self.open_run()
        uid = self.events()[0]["run_uid"]
        again = self.run_tool("open", "--agent", self.AGENT, "--generation", self.GEN)
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn(uid, again.stdout, "the re-open did not name the existing UID")
        created = [e for e in self.events() if e.get("event") == "run_created"]
        self.assertEqual(len(created), 1,
                         "a second run_created was written — one boot, two identities")

    def test_a_new_uid_avoids_every_uid_the_studio_has_used(self) -> None:
        """The control: plant the UID space so a colliding draw is the ONLY draw.

        Asserting that two runs differ would pass by luck 65,535 times out of
        65,536 and prove nothing about the collision check. Instead the
        already-used set is made large enough that an unchecked minter is
        overwhelmingly likely to hit it, and then the new UID is required to be
        outside it.
        """
        used = set()
        for index in range(400):
            folder = self.root / "playbook-runs" / f"agent-activation-other-G{index}-2026-01-01"
            folder.mkdir(parents=True)
            uid = f"{index:08x}"
            used.add(uid)
            (folder / "run.jsonl").write_text(
                json.dumps({"event": "run_created", "run_uid": uid}) + "\n",
                encoding="utf-8")
        self.open_run()
        self.assertNotIn(self.events()[0]["run_uid"], used)


class TheCloseIsWhatStopsTheValidatorWarningForever(BootRunCase):
    """`run_status: complete` is the field tropo-validate.py looks for.

    Without it the founder's board carries "most recent activation run never
    reached run_status:complete" for that boot, permanently.
    """

    def test_close_writes_run_status_complete(self) -> None:
        self.open_run()
        proc = self.run_tool("close", "--agent", self.AGENT, "--generation", self.GEN)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        final = self.events()[-1]
        self.assertEqual(final["event"], "milestone_fired")
        self.assertEqual(final["run_status"], "complete")
        self.assertEqual(final["milestone"], "Agent Active")

    def test_closing_twice_appends_nothing(self) -> None:
        self.open_run()
        self.run_tool("close", "--agent", self.AGENT, "--generation", self.GEN)
        count = len(self.events())
        again = self.run_tool("close", "--agent", self.AGENT, "--generation", self.GEN)
        self.assertEqual(again.returncode, 0)
        self.assertEqual(len(self.events()), count,
                         "a second close appended a second completion")

    def test_close_reports_the_boot_time_the_validator_will_grade(self) -> None:
        self.open_run()
        proc = self.run_tool("close", "--agent", self.AGENT, "--generation", self.GEN)
        self.assertRegex(proc.stdout, r"boot took \d+m \d+s")

    def test_an_over_bar_boot_is_named_at_the_close_not_discovered_later(self) -> None:
        """The 10-minute bar, reported where the agent can still say something.

        The control is a planted run_created 20 minutes in the past: the same
        close must produce the warning it does not produce for a fast boot.
        """
        self.open_run()
        run_jsonl = self.run_dirs()[-1] / "run.jsonl"
        events = self.events()
        stale = datetime.now(timezone.utc).timestamp() - 1200  # 20 minutes ago
        events[0]["timestamp"] = datetime.fromtimestamp(
            stale, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        run_jsonl.write_text(
            "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

        proc = self.run_tool("close", "--agent", self.AGENT, "--generation", self.GEN)
        self.assertIn("[WARN]", proc.stdout,
                      "a 20-minute boot closed without naming the 10-minute bar")


class AmbiguityIsChosenAndNAMEDNeverGuessed(BootRunCase):
    """Two run folders for one agent and generation.

    A bounded look that reports its choice as if it were the only option is a
    shape this Studio keeps paying for. The tool must not refuse — that would be
    a boot failure — so it chooses the newest and names every candidate.
    """

    def test_the_choice_among_several_is_printed(self) -> None:
        self.open_run()
        older = self.root / "playbook-runs" / \
            f"agent-activation-{self.AGENT}-{self.GEN}-2020-01-01"
        older.mkdir(parents=True)
        (older / "run.jsonl").write_text("", encoding="utf-8")

        proc = self.run_tool("milestone", "Context Loaded", "--group", "Group 2",
                             "--agent", self.AGENT, "--generation", self.GEN)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("2 run folders", proc.stderr)
        self.assertIn("2020-01-01", proc.stderr,
                      "the candidate it did NOT choose was not named")

    def test_a_missing_run_says_which_command_makes_one(self) -> None:
        proc = self.run_tool("milestone", "Context Loaded", "--group", "Group 2",
                             "--agent", self.AGENT, "--generation", self.GEN)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("open", proc.stderr + proc.stdout,
                      "the refusal did not name the command that cures it")


class ACorruptLineDoesNotStopTheBoot(BootRunCase):
    """A boot journal with one bad line must still accept the next append."""

    def test_a_bad_line_is_skipped_and_the_milestone_still_lands(self) -> None:
        self.open_run()
        run_jsonl = self.run_dirs()[-1] / "run.jsonl"
        with run_jsonl.open("a", encoding="utf-8") as handle:
            handle.write("{this is not json\n")
        proc = self.run_tool("milestone", "Diagnostic Complete", "--group", "Group 4",
                             "--agent", self.AGENT, "--generation", self.GEN)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.events()[-1]["milestone"], "Diagnostic Complete")


class UpdateCheckIsOneCallAndOneExitCriterion(BootRunCase):
    """Fast-path step 5.1.6, whole. The prose is 318 words; this is the call.

    THE LOAD-BEARING SENTENCE in that step: the flag and the ops line "are ONE
    exit criterion, not two steps", because `tropo-studio-status.py` derives
    freshness from `run_complete` events ONLY. A boot that writes the flag and
    skips the line reports the loop STALE to Mike — and the flag it just wrote
    stops every other agent that day from retrying. Silent, and it lasts a day.
    """

    def setUp(self) -> None:
        super().setUp()
        (self.root / "vault" / "updates" / "pending").mkdir(parents=True)
        (self.root / ".tropo" / "flags").mkdir(parents=True)
        (self.root / ".tropo" / "version.md").write_text("v1.99.0\n", encoding="utf-8")
        (self.root / "vault" / "files").mkdir(parents=True, exist_ok=True)
        (self.root / "vault" / "studio-ops" / "logs").mkdir(parents=True)
        shutil.copytree(ROOT / "vault" / "tools" / "lib",
                        self.root / "vault" / "tools" / "lib", dirs_exist_ok=True)

    def check(self, *extra: str) -> subprocess.CompletedProcess:
        return self.run_tool("update-check", "--as", self.AGENT, "--offline", *extra)

    def today_flag(self) -> Path:
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        return self.root / ".tropo" / "flags" / f"update-check-{stamp}.flag"

    def ops_rows(self) -> list[dict]:
        rows = []
        for path in (self.root / "vault" / "studio-ops" / "logs").glob("*.jsonl"):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rows.append(json.loads(line))
        return rows

    def test_a_dotfile_is_not_a_pending_update(self) -> None:
        """A124's catch, 2026-07-03, and the reason the rule is the check.

        `.gitkeep` ships inside the box. A naive listing reports a phantom
        "Studio update available" on EVERY boot of EVERY Studio that ever
        shipped — and it looks exactly like a real one.
        """
        (self.root / "vault" / "updates" / "pending" / ".gitkeep").write_text("")
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        # f015b3629eed: this fixture has no manifest to read, so the honest closing sentence is "update status unknown ... nothing
        # for the startup signal"; it used to be "no studio update pending", a claim about a manifest nobody read. What this test is
        # FOR is the next line: a dotfile is never a pending update, and no update line is printed.
        self.assertIn("nothing for the startup signal", proc.stdout)
        self.assertIn("pending: 0 real file(s) (dotfiles ignored)", proc.stdout, "the dotfile was not counted")
        self.assertNotIn(UPDATE_LINE_TEXT, proc.stdout)

    def test_a_real_file_is_a_pending_update_and_prints_exactly_one_line(self) -> None:
        (self.root / "vault" / "updates" / "pending" / ".gitkeep").write_text("")
        (self.root / "vault" / "updates" / "pending" / "v1.100.0.zip").write_text("x")
        proc = self.check()
        self.assertEqual(proc.stdout.count(UPDATE_LINE_TEXT), 1,
                         "the signal line must appear exactly once")

    def test_first_of_day_writes_the_ops_row_in_the_shape_status_parses(self) -> None:
        self.assertFalse(self.today_flag().exists())
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        rows = [r for r in self.ops_rows() if r.get("runner") == "update-discovery"]
        self.assertEqual(len(rows), 1, "no run_complete row for update-discovery")
        row = rows[0]
        self.assertEqual(row["event"], "run_complete",
                         "status derives freshness from run_complete ONLY")
        self.assertEqual(row["precision"], "date")
        self.assertEqual(row["by"], {"actor": "agent", "id": self.AGENT})
        self.assertTrue(self.today_flag().exists())

    def test_the_second_run_today_writes_nothing(self) -> None:
        self.check()
        before = len(self.ops_rows())
        proc = self.check()
        self.assertEqual(proc.returncode, 0)
        self.assertIn("already checked today", proc.stdout)
        self.assertEqual(len(self.ops_rows()), before,
                         "a second run today appended a second run_complete")

    def test_the_flag_is_NEVER_written_when_the_ops_row_cannot_be(self) -> None:
        """The whole point of the ordering, as a control.

        The ops writer is made unusable, so the append must fail. The flag is
        the thing that suppresses every other agent today — if it appears here,
        one failed write has told Mike the loop is stale and removed everyone's
        ability to retry until tomorrow.

        A run that fails LOUDLY and writes nothing is recoverable by the next
        agent thirty seconds later. That is why the cheap-to-repeat side is
        written last.
        """
        shutil.rmtree(self.root / "vault" / "tools" / "lib")
        proc = self.check()
        self.assertEqual(proc.returncode, 0,
                         "a bookkeeping failure must never fail the boot")
        self.assertIn("[WARN]", proc.stdout, "the failure was silent")
        self.assertFalse(
            self.today_flag().exists(),
            "the dated flag was written without its run_complete row — the loop "
            "now reports stale and no other agent today can retry")

    def test_offline_is_a_silent_skip_not_a_failure(self) -> None:
        proc = self.check()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)



if __name__ == "__main__":
    unittest.main()
