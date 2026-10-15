#!/usr/bin/env python3
"""f01586c9cc99: a Studio whose studio-ops roster does not exist is UNINITIALISED, not
corrupted, and the status report must still report everything that does not depend on it.

MindBridge (v1.102.0) measured the defect two ways. A fresh box printed the identity
check and one WARN, then nothing: no crew, git, work, metadata, nightly lane or bus
digest, though none of those depend on studio-ops. And as soon as ANY runner created
`vault/studio-ops/logs/` (the boot's own update-check does), the same never-seeded Studio
flipped to `FATAL: studio-ops substrate missing` and exit 1 on every boot, because the old
rule asked whether the FOLDER existed. The roster is what makes the substrate initialised.

The FATAL floor stays, on purpose (F7: an emptied substrate must never read as all-clear):
a roster that exists and is emptied, unreadable, or without a log still returns 1.

Each check is a function run against the real tool and again against a MUTATED COPY of the
tool's source, where it must fail: the rule reverted to folder existence, the per-section
guard removed, and an ops write added to the uninitialised report.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
IDENTITY = ("---\nstudio_id: f015aaaabbbb\nmint_prefix: f015\ncreated: '2026-09-06'\nminted_by: test\n"
            "hq_registered: false\nschema_version: 1\nentity_name: fixture\n---\n\n# Studio Identity\n")
RUN_ROW = '{"at":"2026-10-03T00:00:00Z","runner":"update-discovery","event":"run_complete"}\n'


def make_box(tmp: Path, tool_text: str | None = None) -> Path:
    """A bare box: the status tool, the mint tool and lib/, as a real box carries them."""
    root = tmp / "box"
    (root / "vault" / "tools").mkdir(parents=True)
    shutil.copy(TOOLS / "tropo-mint-id.py", root / "vault" / "tools" / "tropo-mint-id.py")
    status = root / "vault" / "tools" / "tropo-studio-status.py"
    if tool_text is None:
        shutil.copy(TOOLS / "tropo-studio-status.py", status)
    else:
        status.write_text(tool_text, encoding="utf-8")
    shutil.copytree(TOOLS / "lib", root / "vault" / "tools" / "lib",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (root / ".tropo").mkdir()
    (root / ".tropo" / "studio-identity.md").write_text(IDENTITY)
    return root


def run_status(root: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(root / "vault" / "tools" / "tropo-studio-status.py"), "--as", "po", "--no-emit", *extra],
        cwd=str(root), capture_output=True, text=True, timeout=180)


def tree(root: Path):
    return sorted(str(p.relative_to(root)) for p in (root / "vault").rglob("*") if p.is_file()
                  and "tools" not in p.relative_to(root).parts[:2])


def mutated_tool(old: str, new: str) -> str:
    text = (TOOLS / "tropo-studio-status.py").read_text(encoding="utf-8")
    assert text.count(old) == 1, "mutation anchor must match exactly once, got %d" % text.count(old)
    return text.replace(old, new)


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------


def check_logs_only_studio_is_uninitialised_not_fatal(tmp: Path, tool_text=None):
    root = make_box(tmp, tool_text)
    logs = root / "vault" / "studio-ops" / "logs"
    logs.mkdir(parents=True)
    (logs / "shard.jsonl").write_text(RUN_ROW)
    r = run_status(root)
    out = r.stdout + r.stderr
    assert "FATAL" not in out, out[-600:]
    assert r.returncode == 0, (r.returncode, out[-600:])
    assert "[WARN] studio-ops substrate not initialised" in out, out[-600:]
    assert "roster.json absent" in out, out[-600:]


def check_the_other_sections_still_report(tmp: Path, tool_text=None):
    root = make_box(tmp, tool_text)
    (root / "vault" / "studio-ops" / "logs").mkdir(parents=True)
    ((root / "vault" / "studio-ops" / "logs") / "shard.jsonl").write_text(RUN_ROW)
    r = run_status(root)
    out = r.stdout + r.stderr
    for title in ("studio identity", "git state", "studio metadata", "nightly candidate lane",
                  "work management", "recent bus digest"):
        assert title in out, "%r section is missing from the uninitialised report:\n%s" % (title, out[-900:])
    # identity comes first, before the ops WARN
    assert out.index("studio identity") < out.index("studio-ops substrate not initialised"), out[:600]


def check_a_section_that_cannot_run_says_so_instead_of_failing(tmp: Path, tool_text=None):
    root = make_box(tmp, tool_text)           # no agents/ folder: the crew section cannot run
    r = run_status(root)
    out = r.stdout + r.stderr
    assert r.returncode == 0, (r.returncode, out[-700:])
    assert "[WARN] crew unavailable" in out, out[-700:]
    assert "Traceback" not in out, out[-700:]


def check_the_uninitialised_report_writes_nothing(tmp: Path, tool_text=None):
    root = make_box(tmp, tool_text)
    (root / "vault" / "studio-ops" / "logs").mkdir(parents=True)
    ((root / "vault" / "studio-ops" / "logs") / "shard.jsonl").write_text(RUN_ROW)
    before = {p: (root / p).read_bytes() for p in tree(root)}
    r = subprocess.run([sys.executable, str(root / "vault" / "tools" / "tropo-studio-status.py"), "--as", "po"],
                       cwd=str(root), capture_output=True, text=True, timeout=180)   # NO --no-emit: a real run
    after = {p: (root / p).read_bytes() for p in tree(root)}
    assert before == after, "the uninitialised report changed substrate: %s" % sorted(set(before) ^ set(after) | {p for p in before if p in after and before[p] != after[p]})
    assert r.returncode == 0, r.stdout[-400:] + r.stderr[-400:]


class UninitialisedStudioReports(unittest.TestCase):
    """MUTATIONS (verdict flips), applied to a copy of the tool by the control tests."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    # -- the behaviour -------------------------------------------------------

    def test_a_studio_with_only_run_logs_is_uninitialised_not_fatal(self):
        check_logs_only_studio_is_uninitialised_not_fatal(self.tmp)

    def test_the_other_sections_still_report(self):
        check_the_other_sections_still_report(self.tmp)

    def test_a_section_that_cannot_run_says_so_instead_of_failing(self):
        check_a_section_that_cannot_run_says_so_instead_of_failing(self.tmp)

    def test_the_uninitialised_report_writes_nothing(self):
        check_the_uninitialised_report_writes_nothing(self.tmp)

    def test_a_fresh_box_with_no_ops_folder_also_reports_everything_else(self):
        root = make_box(self.tmp)
        r = run_status(root)
        out = r.stdout + r.stderr
        self.assertEqual(0, r.returncode, out[-600:])
        self.assertIn("[WARN] studio-ops substrate not initialised", out)
        self.assertIn("vault/studio-ops absent", out)
        self.assertIn("studio metadata", out)

    def test_json_says_uninitialised_and_carries_the_sections(self):
        root = make_box(self.tmp)
        r = run_status(root, "--json")
        payload = json.loads(r.stdout)
        self.assertTrue(payload["uninitialised"])
        self.assertIn("studio identity", payload["sections"])
        self.assertIn("studio-ops schedule state", payload["sections"])

    # -- the floor is intact: a roster that EXISTS keeps every old refusal -------

    def _initialised(self, roster, log=None):
        root = make_box(self.tmp)
        ops = root / "vault" / "studio-ops"
        ops.mkdir(parents=True)
        (ops / "roster.json").write_text(roster)
        if log is not None:
            logs = ops / "logs"
            logs.mkdir()
            (logs / "shard.jsonl").write_text(log)
        return root

    def test_a_roster_with_no_log_at_all_is_still_fatal(self):
        r = run_status(self._initialised('{"items":[{"runner":"sa.fixture","cadence":"daily"}]}'))
        self.assertEqual(1, r.returncode, r.stdout + r.stderr)
        self.assertIn("FATAL: studio-ops substrate missing", r.stdout)
        self.assertIn("studio identity", r.stdout)   # identity still prints first

    def test_a_roster_that_was_emptied_is_still_fatal(self):
        r = run_status(self._initialised('{"items": []}', RUN_ROW))
        self.assertEqual(1, r.returncode)
        self.assertIn("FATAL: studio-ops roster has no items", r.stdout)

    def test_an_unreadable_roster_is_still_fatal_not_uninitialised(self):
        r = run_status(self._initialised("{not json", RUN_ROW))
        self.assertEqual(1, r.returncode)
        self.assertIn("FATAL: studio-ops substrate unreadable", r.stdout)
        self.assertNotIn("not initialised", r.stdout)

    # -- controls: revert the mechanism in a copy of the tool; the verdict flips ------

    def test_control_the_old_folder_exists_rule_makes_the_logs_only_studio_fatal_again(self):
        old_rule = mutated_tool("    if not os.path.exists(ROSTER):\n        # No roster means",
                                "    if not os.path.isdir(OPS):\n        # No roster means")
        (self.tmp / "m1").mkdir()
        with self.assertRaises(AssertionError):
            check_logs_only_studio_is_uninitialised_not_fatal(self.tmp / "m1", old_rule)

    def test_control_without_the_section_guard_a_missing_input_takes_the_report_down(self):
        unguarded = mutated_tool("        result = section(*args)\n        return result[0], result[1]\n    except Exception as exc:  # noqa: BLE001 -- the report must complete and say what failed\n",
                                 "        result = section(*args)\n        return result[0], result[1]\n    except ZeroDivisionError as exc:  # noqa: BLE001 -- mutation: nothing is caught\n")
        with self.assertRaises(AssertionError):
            (self.tmp / "m2").mkdir()
            check_a_section_that_cannot_run_says_so_instead_of_failing(self.tmp / "m2", unguarded)

    def test_control_an_ops_write_in_the_uninitialised_report_is_caught(self):
        writes = mutated_tool("    why = '%s absent' % (OPS if not os.path.isdir(OPS) else ROSTER)\n",
                              "    _ops_log_module().append_row(pathlib.Path(ROOT), {'at': '2026-10-03T00:00:00Z', 'runner': 'tropo-studio-status', 'event': 'status_check'})\n"
                              "    why = '%s absent' % (OPS if not os.path.isdir(OPS) else ROSTER)\n")
        with self.assertRaises(AssertionError):
            (self.tmp / "m3").mkdir()
            check_the_uninitialised_report_writes_nothing(self.tmp / "m3", writes)

    def test_control_the_baseline_checks_pass_against_the_real_tool(self):
        for i, check in enumerate((check_logs_only_studio_is_uninitialised_not_fatal,
                                   check_the_other_sections_still_report,
                                   check_a_section_that_cannot_run_says_so_instead_of_failing,
                                   check_the_uninitialised_report_writes_nothing)):
            (self.tmp / ("b%d" % i)).mkdir()
            check(self.tmp / ("b%d" % i))


if __name__ == "__main__":
    unittest.main()
