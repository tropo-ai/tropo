#!/usr/bin/env python3
"""A hold written by the documented command is read back with its text (task f015fc44d51b).

WHY THIS FILE EXISTS. `tropo-ops-log.py append --event held --result "<why>"` stored the text under `result`, and the
status tool's `bucket_for` read `reason` for a held row, so the report printed `held: no reason recorded`. The writer and
the reader were built apart and no test wrote a row through the tool and read it back through the report. This file does
that, in a fixture Studio, through the production CLI `main()` and the production status functions (`_ops_rows`,
`last_event_per_runner`, `bucket_for`, `section_ops`).

What the cure is, in the words of the task: the reader accepts both keys for a held row (so old rows stay readable), and
the writer stores `reason` for a held row. Four rows V88 wrote by hand on 1 December carry `reason`; the fixture below is
one of them, byte for byte, so the old shape is pinned on a real row.

Beside the cure, the one line also had a second defect, found while reading it: the reason was cut with
`.rstrip(', )')`, which exists only to trim a badly written default and ate the closing parenthesis (or a comma) of a
real reason. It is pinned on its own.

Not built, and not pinned here: the task's step 4 (a hold whose runner's cadence was relaxed after the hold row printing
that fact). The task calls it optional and it changes what a boot prints; it waits for an order.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

TOOLS = Path(__file__).resolve().parents[1]
STUDIO = TOOLS.parents[1]
README = STUDIO / "vault" / "studio-ops" / "README.md"
NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
RUNNER = "sa.vault-janitor"
AT = "2026-12-02T09:00:00Z"  # three hours before NOW, so the report says "3h ago"
AGO = "3h ago"
NONE = "no reason recorded"

#: One of the four holds V88 wrote on 1 December, copied byte for byte from vault/studio-ops/logs/: the old shape, `reason`.
V88_HOLD = {
    "at": "2026-12-01T03:27:14Z", "by": {"actor": "agent", "id": "vela-v88"}, "event": "held", "runner": RUNNER,
    "reason": "Held by Vela V88 pending Mike's decision on the 2026-11-28 studio-ops review (f01543b30c6b): a daily agent "
              "run costs about 70,000 to 125,000 tokens and has reported the same items for weeks; the review proposes "
              "weekly or a script. Dispatch on Mike's word.",
}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Seam(unittest.TestCase):
    """A fixture Studio, the production writer CLI, and the production report."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / "vault" / "studio-ops" / "logs").mkdir(parents=True)
        self.cli = load("held_reason_cli", TOOLS / "tropo-ops-log.py")
        self.cli.STUDIO = self.root
        self.status = load("held_reason_status", TOOLS / "tropo-studio-status.py")
        self.status.ROOT = str(self.root)
        self.status.NOW = NOW

    def append(self, *argv):
        """The documented command, through the CLI's own main(); its output, after it exits 0."""
        out = io.StringIO()
        try:
            with patch.object(sys, "argv", ["tropo-ops-log.py", "append", *argv]), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(out):
                code = self.cli.main()
        except SystemExit as refused:  # the CLI's own parser refused the words: that is this test's failure, by assertion
            self.fail(f"the command was refused by its own parser (exit {refused.code}): {argv}\n{out.getvalue()}")
        self.assertEqual(0, code, out.getvalue())
        return out.getvalue()

    def hold_by_hand(self, row, instance="1111111111111111"):
        """A row already on disk, written some other way than the CLI (a hand-written shard line)."""
        self.cli.ops_log.append_row(self.root, row, instance=instance)

    def rows(self):
        rows, bad = self.cli.ops_log.read_rows(self.root)
        self.assertEqual(0, bad)
        return rows

    def report(self, runner=RUNNER):
        """(bucket, detail, the printed line) for one roster item, read the way a boot reads it."""
        rows, bad = self.status._ops_rows(str(self.root))
        self.assertEqual(0, bad)
        item = {"runner": runner, "cadence": "weekly"}
        bucket, detail = self.status.bucket_for(item, self.status.last_event_per_runner(rows), NOW)
        lines = self.status.section_ops({"items": [item]}, rows, bad)[1]
        printed = [line for line in lines if runner in line]
        self.assertEqual(1, len(printed), lines)
        return bucket, detail, printed[0]

    def printed(self, detail, runner=RUNNER):
        return f"  [HELD   ] {runner:<24} {'weekly':<14} {detail}"

    def assert_held(self, text, runner=RUNNER, ago=AGO):
        bucket, detail, line = self.report(runner)
        self.assertEqual(("held", f"held: {text} ({ago})"), (bucket, detail))
        self.assertEqual(self.printed(detail, runner), line)


class TheWriterAndTheReaderAgree(Seam):
    def test_a_hold_written_by_the_documented_command_prints_its_text(self):
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--result", "weekly now; waiting for the roster tools")
        self.assert_held("weekly now; waiting for the roster tools")

    def test_a_hold_written_before_the_cure_with_result_alone_still_prints_its_text(self):
        # what the CLI wrote until now: the text under `result`, no `reason`
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "result": "written under result",
                           "precision": "datetime", "by": {"actor": "tool", "id": "tropo-ops-log"}})
        self.assert_held("written under result")

    def test_a_hold_with_the_reason_key_prints_as_it_always_did(self):
        # pin, green before the cure: V88's real row
        self.hold_by_hand(V88_HOLD)
        bucket, detail, _line = self.report()
        self.assertEqual("held", bucket)
        self.assertEqual(f"held: {V88_HOLD['reason']} (33h ago)", detail)

    def test_reason_wins_when_a_row_carries_both_keys(self):
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "reason": "the reason",
                           "result": "the result", "by": {"actor": "agent", "id": "x"}})
        self.assert_held("the reason")

    def test_a_hold_with_no_text_says_so(self):
        # pin, green before the cure: an honest gap prints as one, never as an empty or None
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "by": {"actor": "agent", "id": "x"}})
        self.assert_held(NONE)

    def test_a_hold_appended_without_text_says_so(self):
        # the command with no --result writes an empty string; an empty string is no reason
        self.append("--runner", RUNNER, "--event", "held", "--at", AT)
        self.assert_held(NONE)

    def test_a_blank_text_is_no_text(self):
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "reason": "   ", "result": "",
                           "by": {"actor": "agent", "id": "x"}})
        self.assert_held(NONE)

    def test_a_reason_that_is_not_text_does_not_crash_the_report_and_falls_back(self):
        # a number under `reason` made `.rstrip` raise and took the whole report down; the result still reads
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "reason": 7, "result": "the result",
                           "by": {"actor": "agent", "id": "x"}})
        try:
            self.report()
        except AssertionError:
            raise
        except Exception as error:  # a crash is this test's failure, and it must fail by assertion
            self.fail(f"the report crashed on a held row whose reason is not text: {error!r}")
        self.assert_held("the result")


class AStaleHoldIsReplacedHonestly(Seam):
    def test_a_newer_hold_through_the_tool_replaces_the_old_one_and_reads(self):
        self.hold_by_hand(V88_HOLD)
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--by-actor", "agent", "--by-id", "vela-v89",
                    "--result", "weekly since 2 December; held until the roster tools exist")
        self.assert_held("weekly since 2 December; held until the roster tools exist")

    def test_the_old_rows_stay_in_the_log_and_nothing_is_edited(self):
        self.hold_by_hand(V88_HOLD)
        before = (self.root / "vault" / "studio-ops" / "logs" / "1111111111111111.jsonl").read_bytes()
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--result", "newer")
        shards = sorted((self.root / "vault" / "studio-ops" / "logs").glob("*.jsonl"))
        self.assertEqual(2, len(shards))
        self.assertEqual(before, (self.root / "vault" / "studio-ops" / "logs" / "1111111111111111.jsonl").read_bytes())
        self.assertEqual(2, len(self.rows()))

    def test_a_date_only_hold_counts_as_the_end_of_its_day_so_a_later_timestamped_hold_does_not_replace_it(self):
        # pin, green before the README clause: the one case where "a newer hold replaces an older one" is not true, found
        # and measured by Argus A222 at the gate of 9d5159559. The README says so (the next test); this is the mechanism.
        self.hold_by_hand({"at": "2026-12-02", "precision": "date", "runner": RUNNER, "event": "held",
                           "reason": "date-only, written first", "by": {"actor": "agent", "id": "x"}})
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--result", "timestamped, written later that day")
        self.assert_held("date-only, written first", ago="today (date precision)")


class WhatTheWriterStores(Seam):
    def test_a_hold_is_stored_under_reason(self):
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--result", "the why")
        (row,) = self.rows()
        self.assertEqual("the why", row.get("reason"), row)

    def test_a_hold_is_stored_under_reason_alone(self):
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--result", "the why")
        (row,) = self.rows()
        self.assertNotIn("result", row, "one key holds the text, so a later reader cannot pick the other")

    def test_other_events_keep_the_result_key(self):
        # pin, green before the cure: run_failed's report reads `result`, and every other event is untouched
        self.append("--runner", RUNNER, "--event", "run_failed", "--at", AT, "--result", "disk full")
        self.append("--runner", "other", "--event", "run_complete", "--at", AT, "--result", "all fine")
        failed, done = self.rows()
        self.assertEqual(("disk full", None), (failed.get("result"), failed.get("reason")), failed)
        self.assertEqual(("all fine", None), (done.get("result"), done.get("reason")), done)
        bucket, detail, _line = self.report()
        self.assertEqual(("failing", "last run FAILED 3h ago: disk full"), (bucket, detail))

    def test_the_text_is_cut_at_400_characters_as_before(self):
        # pin, green before the cure: whichever key holds the text, it is the first 400 characters
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--result", "x" * 500)
        (row,) = self.rows()
        self.assertEqual("x" * 400, row.get("reason") or row.get("result"))

    def test_the_other_columns_of_a_hold_are_as_before(self):
        # pin, green before the cure
        self.append("--runner", RUNNER, "--event", "held", "--at", AT, "--by-actor", "agent", "--by-id", "vela-v89",
                    "--result", "x")
        (row,) = self.rows()
        self.assertEqual({"at": AT, "precision": "datetime", "runner": RUNNER, "event": "held",
                          "by": {"actor": "agent", "id": "vela-v89"}},
                         {key: row[key] for key in ("at", "precision", "runner", "event", "by")})


class AReasonIsKeptWhole(Seam):
    def test_a_reason_ending_in_a_parenthesis_is_kept_whole(self):
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "reason": "pending Mike (2 December)",
                           "by": {"actor": "agent", "id": "x"}})
        self.assert_held("pending Mike (2 December)")

    def test_a_reason_ending_in_a_comma_is_kept_whole(self):
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "reason": "waiting on Argus,",
                           "by": {"actor": "agent", "id": "x"}})
        self.assert_held("waiting on Argus,")

    def test_trailing_spaces_of_a_reason_are_still_trimmed(self):
        # pin, green before the cure: the old cut also trimmed trailing spaces (and only trailing ones)
        self.hold_by_hand({"at": AT, "runner": RUNNER, "event": "held", "reason": "padded   ",
                           "by": {"actor": "agent", "id": "x"}})
        self.assert_held("padded")


class TheReadmeExampleRunsAsPrinted(Seam):
    """The README says which command writes a hold. A command written into a document is a claim about a mechanism: run it."""

    def example(self):
        blocks = re.findall(r"```\n(.*?)```", README.read_text(encoding="utf-8"), re.S)
        held = [block for block in blocks if "--event held" in block]
        self.assertEqual(1, len(held), f"the README holds exactly one worked example of a hold, found {len(held)}")
        words = shlex.split(held[0].replace("\\\n", " "))
        self.assertEqual(["python3", "vault/tools/tropo-ops-log.py", "append"], words[:3])
        return words[3:]

    def test_the_readme_example_for_a_hold_writes_a_row_the_report_reads(self):
        argv = self.example()
        self.append(*argv)
        runner, text = argv[argv.index("--runner") + 1], argv[argv.index("--result") + 1]
        bucket, detail, _line = self.report(runner)
        self.assertEqual("held", bucket)
        self.assertTrue(detail.startswith(f"held: {text} ("), detail)

    def test_the_readme_says_a_newer_hold_replaces_an_older_one(self):
        text = README.read_text(encoding="utf-8")
        self.assertIn("A newer `held` row replaces an older one", text)

    def test_the_readme_says_a_date_only_hold_counts_as_the_end_of_its_day(self):
        text = README.read_text(encoding="utf-8")
        self.assertIn("A date-only `at` counts as the end of its day", text)
        self.assertIn("write holds with the default timestamp", text)


REACHED = "@REACHED@"


def _clean_env():
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(Path.home()), "PYTHONDONTWRITEBYTECODE": "1",
           "COLUMNS": "400"}
    if os.environ.get("TMPDIR"):
        env["TMPDIR"] = os.environ["TMPDIR"]
    return env


class ControlTheHeldReasonTestsAreLoadBearing(unittest.TestCase):
    """Each slip below, applied to a throwaway copy of the tools, turns its named tests red BY ASSERTION, at the words it
    names, and the same tests are green again after the restore. A mutant that was never reached, or that dies by an
    error, counts as missed (the same harness shape as test_project_milestone_f015d8ac0dc6.AC8EachPartIsLoadBearing).

    The slips are mine, written after the build, as "someone edits X and forgets Y". The non-author's own slips are the
    other half and are his to write."""

    MODULE = Path(__file__).name
    #: key: (the slip, the file under the Studio root, the anchor, its replacement, ((test, the words its failure holds), ...))
    MUTATIONS = {
        "a": ("someone makes the reader read only `reason`, as it did before the cure",
              "vault/tools/tropo-studio-status.py",
              "    for key in ('reason', 'result'):\n",
              "    @REACHED@\n"
              "    for key in ('reason',):\n",
              (("TheWriterAndTheReaderAgree::test_a_hold_written_before_the_cure_with_result_alone_still_prints_its_text",
                "'held: no reason recorded (3h ago)'"),)),
        "b": ("someone lets `result` win over `reason` when a row has both",
              "vault/tools/tropo-studio-status.py",
              "    for key in ('reason', 'result'):\n",
              "    @REACHED@\n"
              "    for key in ('result', 'reason'):\n",
              (("TheWriterAndTheReaderAgree::test_reason_wins_when_a_row_carries_both_keys",
                "'held: the result (3h ago)'"),)),
        "c": ("someone drops the blank check, so a blank or empty reason prints as a blank",
              "vault/tools/tropo-studio-status.py",
              "        if isinstance(text, str) and text.strip():\n",
              "        @REACHED@\n"
              "        if isinstance(text, str):\n",
              (("TheWriterAndTheReaderAgree::test_a_blank_text_is_no_text", "'held:  (3h ago)'"),
               ("TheWriterAndTheReaderAgree::test_a_hold_appended_without_text_says_so", "'held:  (3h ago)'"))),
        "d": ("someone drops the text check, so a number under `reason` is read as text",
              "vault/tools/tropo-studio-status.py",
              "        if isinstance(text, str) and text.strip():\n",
              "        @REACHED@\n"
              "        if text and text.strip():\n",
              (("TheWriterAndTheReaderAgree::test_a_reason_that_is_not_text_does_not_crash_the_report_and_falls_back",
                "the report crashed on a held row whose reason is not text"),)),
        "e1": ("someone restores the old cut that trims ', )' from a reason (the closing parenthesis goes)",
               "vault/tools/tropo-studio-status.py",
               "            return text.rstrip()\n",
               "            @REACHED@\n"
               "            return text.rstrip(', )')\n",
               (("AReasonIsKeptWhole::test_a_reason_ending_in_a_parenthesis_is_kept_whole",
                 "'held: pending Mike (2 December (3h ago)'"),)),
        "e2": ("someone restores the old cut that trims ', )' from a reason (the closing comma goes)",
               "vault/tools/tropo-studio-status.py",
               "            return text.rstrip()\n",
               "            @REACHED@\n"
               "            return text.rstrip(', )')\n",
               (("AReasonIsKeptWhole::test_a_reason_ending_in_a_comma_is_kept_whole",
                 "'held: waiting on Argus (3h ago)'"),)),
        "f": ("someone leaves the writer storing a hold's text under `result`, as before",
              "vault/tools/tropo-ops-log.py",
              "    text_key = \"reason\" if args.event == \"held\" else \"result\"\n",
              "    @REACHED@\n"
              "    text_key = \"result\"\n",
              (("WhatTheWriterStores::test_a_hold_is_stored_under_reason", "'the why' != None"),
               ("WhatTheWriterStores::test_a_hold_is_stored_under_reason_alone", "'result' unexpectedly found"))),
        "g": ("someone makes the writer store `reason` for every event, a failed run's text included",
              "vault/tools/tropo-ops-log.py",
              "    text_key = \"reason\" if args.event == \"held\" else \"result\"\n",
              "    @REACHED@\n"
              "    text_key = \"reason\"\n",
              (("WhatTheWriterStores::test_other_events_keep_the_result_key", "(None, 'disk full')"),)),
        "m": ("someone, moving the text to its own key, drops the 400-character cut",
              "vault/tools/tropo-ops-log.py",
              "    row = {\n"
              "        \"at\": args.at or _now(),\n"
              "        \"precision\": args.precision,\n"
              "        \"runner\": args.runner,\n"
              "        \"event\": args.event,\n"
              "        text_key: str(args.result)[:400],\n",
              "    @REACHED@\n"
              "    row = {\n"
              "        \"at\": args.at or _now(),\n"
              "        \"precision\": args.precision,\n"
              "        \"runner\": args.runner,\n"
              "        \"event\": args.event,\n"
              "        text_key: str(args.result),\n",
              (("WhatTheWriterStores::test_the_text_is_cut_at_400_characters_as_before", "[55 chars]"),)),
        "h": ("someone makes bucket_for read `reason` directly again, past the helper",
              "vault/tools/tropo-studio-status.py",
              "        return 'held', 'held: %s (%s)' % (held_reason(ev), since(t, now))\n",
              "        @REACHED@\n"
              "        return 'held', 'held: %s (%s)' % (ev.get('reason', 'no reason recorded'), since(t, now))\n",
              (("TheWriterAndTheReaderAgree::test_a_hold_written_before_the_cure_with_result_alone_still_prints_its_text",
                "'held: no reason recorded (3h ago)'"),)),
        "i": ("someone replaces the honest default with an empty string",
              "vault/tools/tropo-studio-status.py",
              "    return 'no reason recorded'\n",
              "    @REACHED@\n"
              "    return ''\n",
              (("TheWriterAndTheReaderAgree::test_a_hold_with_no_text_says_so", "'held:  (3h ago)'"),)),
        # the README is a document: no code to reach, so the anchor count and the restore's sha256 stand in for the marker
        "j": ("someone deletes the worked example of a hold from the README",
              "vault/studio-ops/README.md",
              "```\n"
              "python3 vault/tools/tropo-ops-log.py append --runner example-loop --event held \\\n"
              "        --result \"held until the weekly script exists\" --by-actor agent --by-id vela-v89\n"
              "```\n",
              "",
              (("TheReadmeExampleRunsAsPrinted::test_the_readme_example_for_a_hold_writes_a_row_the_report_reads",
                "the README holds exactly one worked example of a hold, found 0"),)),
        "k": ("someone edits the README's example so it names a different key than the writer stores",
              "vault/studio-ops/README.md",
              "--result \"held until the weekly script exists\"",
              "--reason \"held until the weekly script exists\"",
              (("TheReadmeExampleRunsAsPrinted::test_the_readme_example_for_a_hold_writes_a_row_the_report_reads",
                "the command was refused by its own parser"),)),
        "l": ("someone deletes the README's sentence that a newer hold replaces an older one",
              "vault/studio-ops/README.md",
              "A newer `held` row replaces an older one",
              "A hold stays",
              (("TheReadmeExampleRunsAsPrinted::test_the_readme_says_a_newer_hold_replaces_an_older_one", "not found in"),)),
        "n": ("someone deletes the README's warning that a date-only hold counts as the end of its day",
              "vault/studio-ops/README.md",
              "A date-only `at` counts as the end of its day",
              "A date-only `at` is fine",
              (("TheReadmeExampleRunsAsPrinted::test_the_readme_says_a_date_only_hold_counts_as_the_end_of_its_day",
                "not found in"),)),
        "o": ("someone deletes the README's advice to write holds with the default timestamp",
              "vault/studio-ops/README.md",
              "write holds with the default timestamp",
              "write holds any way you like",
              (("TheReadmeExampleRunsAsPrinted::test_the_readme_says_a_date_only_hold_counts_as_the_end_of_its_day",
                "not found in"),)),
    }

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="held-reason-controls-")).resolve()
        cls.studio = cls.tmp / "studio"
        tools = cls.studio / "vault" / "tools"
        shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc"))
        (tools / "tests").mkdir()
        shutil.copy2(TOOLS / "tests" / cls.MODULE, tools / "tests" / cls.MODULE)
        (cls.studio / "vault" / "studio-ops").mkdir(parents=True)
        shutil.copy2(README, cls.studio / "vault" / "studio-ops" / "README.md")
        cls.log = cls.studio / "mutants-reached.log"
        names = sorted({name for entry in cls.MUTATIONS.values() for name, _where in entry[4]})
        baseline = cls.run_named(cls, names, "baseline")
        if baseline.returncode != 0 or baseline.outcomes != {name: () for name in names}:
            shutil.rmtree(cls.tmp, ignore_errors=True)
            raise AssertionError("the UNMUTATED copy is not green on the named tests, so no mutation result would mean "
                                 f"anything: {baseline.outcomes}\n{baseline.stdout[-1500:]}")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_named(self, names, label):
        """The named tests of the throwaway copy in their own pytest: exit code, output, last line, and each test's outcome
        from its junit report as {Class::test: ((failure or error or skipped, message), ...)}."""
        report = self.tmp / f"{label}.xml"
        module = self.studio / "vault" / "tools" / "tests" / self.MODULE
        proc = subprocess.run([sys.executable, "-B", "-m", "pytest", *(f"{module}::{name}" for name in names), "-q",
                               "-p", "no:cacheprovider", "--no-header", "-rf", f"--junitxml={report}"],
                              cwd=self.studio, capture_output=True, text=True, env=_clean_env(), timeout=600)
        outcomes = {}
        if report.is_file():
            for case in ElementTree.parse(report).iter("testcase"):
                name = f"{case.get('classname', '').rsplit('.', 1)[-1]}::{case.get('name')}"
                outcomes[name] = tuple((child.tag, child.get("message") or "") for child in case
                                       if child.tag in ("failure", "error", "skipped"))
        lines = proc.stdout.strip().splitlines()
        return SimpleNamespace(returncode=proc.returncode, stdout=proc.stdout + proc.stderr,
                               summary=lines[-1] if lines else "", outcomes=outcomes)

    def reached_line(self, key):
        return f"with open({str(self.log)!r}, 'a', encoding='utf-8') as _reached: _reached.write({key + chr(10)!r})"

    def reached(self, key):
        return self.log.read_text(encoding="utf-8").splitlines().count(key) if self.log.is_file() else 0

    def check_mutation(self, key):
        slip, rel, old, new, expected = self.MUTATIONS[key]
        names = [name for name, _where in expected]
        target = self.studio / rel
        original = target.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        text = original.decode("utf-8")
        self.assertEqual(1, text.count(old), f"({key}) the mutation anchor drifted in {rel}: {old.strip()[:80]!r}")
        code = rel.endswith(".py")
        before = self.reached(key)
        target.write_bytes(text.replace(old, new.replace(REACHED, self.reached_line(key))).encode("utf-8"))
        try:
            mutated = self.run_named(names, f"{key}-mutated")
        finally:
            target.write_bytes(original)
        self.assertEqual(digest, hashlib.sha256(target.read_bytes()).hexdigest(), f"({key}) the restored copy's sha256")

        hits = self.reached(key) - before
        if code:  # the mutant ran: a mutant that was never reached proves nothing
            self.assertGreater(hits, 0, f"({key}) {slip}: the mutated code never ran:\n{mutated.stdout[-1500:]}")
        self.assertEqual(1, mutated.returncode, f"({key}) {slip}: the named tests stayed green:\n{mutated.stdout[-1500:]}")
        self.assertIn("failed", mutated.summary, f"({key}) {slip}: no failure reported: {mutated.summary}")
        self.assertNotIn("error", mutated.summary, f"({key}) {slip}: it died by ERROR, which counts as missed: {mutated.summary}")
        self.assertEqual(set(names), set(mutated.outcomes), f"({key}) the run was not the named tests: {mutated.outcomes}")
        for name, where in expected:
            kinds = mutated.outcomes[name]
            self.assertEqual(["failure"], [kind for kind, _message in kinds], f"({key}) {slip}: {name} did not fail: {kinds}")
            self.assertTrue(kinds[0][1].startswith("AssertionError"),
                            f"({key}) {slip}: {name} failed by {kinds[0][1][:300]!r}, not by an assertion")
            self.assertIn(where, kinds[0][1], f"({key}) {slip}: {name} went red elsewhere than at {where!r}: "
                                              f"{kinds[0][1][:300]!r}")

        restored = self.run_named(names, f"{key}-restored")
        self.assertEqual(0, restored.returncode, f"({key}) {slip}: still red after the restore:\n{restored.stdout[-1500:]}")
        self.assertEqual({name: () for name in names}, restored.outcomes, f"({key}) the restored run: {restored.summary}")
        self.assertEqual(hits, self.reached(key) - before, f"({key}) the restored code still writes the line")
        for name, where in expected:
            print(f"({key}) reached {hits}; red at {where!r}; {name}: {mutated.outcomes[name][0][1].strip().splitlines()[0][:200]}")
        print(f"({key}) mutated: {mutated.summary}; restored: {restored.summary}; restored sha256 {digest}")

    def test_mutation_a_reader_reads_reason_only(self):
        self.check_mutation("a")

    def test_mutation_b_result_wins_over_reason(self):
        self.check_mutation("b")

    def test_mutation_c_a_blank_reason_prints_blank(self):
        self.check_mutation("c")

    def test_mutation_d_a_number_is_read_as_text(self):
        self.check_mutation("d")

    def test_mutation_e_the_old_cut_eats_a_closing_parenthesis_or_comma(self):
        self.check_mutation("e1")
        self.check_mutation("e2")

    def test_mutation_f_the_writer_stores_a_hold_under_result(self):
        self.check_mutation("f")

    def test_mutation_g_the_writer_stores_reason_for_every_event(self):
        self.check_mutation("g")

    def test_mutation_m_the_400_character_cut_is_dropped(self):
        self.check_mutation("m")

    def test_mutation_h_bucket_for_bypasses_the_helper(self):
        self.check_mutation("h")

    def test_mutation_i_the_default_is_an_empty_string(self):
        self.check_mutation("i")

    def test_mutation_j_the_readme_loses_its_example(self):
        self.check_mutation("j")

    def test_mutation_k_the_readme_example_names_the_wrong_flag(self):
        self.check_mutation("k")

    def test_mutation_l_the_readme_loses_its_sentence(self):
        self.check_mutation("l")

    def test_mutation_n_the_readme_loses_its_date_only_warning(self):
        self.check_mutation("n")
        self.check_mutation("o")


if __name__ == "__main__":
    unittest.main()
