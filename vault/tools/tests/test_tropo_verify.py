#!/usr/bin/env python3
"""f0153d5c0e74 — tropo-verify, the acceptance suite. One class per criterion.

Session V1 (argus-a187, 2026-09-19) builds AC1 to AC4. V2 adds
ReceiptInTheRunJournal and NewVerdictsNeverReadGreen; V3 adds ShowAndClose
and ComposedChain.

Every test runs the tool against a throwaway Studio: a real git repository in a
temporary directory, with its worktrees made in a second temporary directory.
Nothing here touches this Studio's tree or its `.git`.

Each class is built around the state its criterion names as the one that prints
the same thing, and carries a control that removes the mechanism and watches
the verdict change:

  WorktreeIsolation         a run in the shared tree that happened to change nothing
                            prints like a run in a worktree
  VerdictFromBytes          `Ran 0 tests ... OK` and a real pass both exit 0
  ControlMustChangeVerdict  an inert control and a working one both let the command pass
  RefuseTheUnrunnable       a loader error and a failing test both exit nonzero

    python3 -m unittest vault.tools.tests.test_tropo_verify
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

TOOLS = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


VERIFY = _load("tropo_verify_under_test", TOOLS / "tropo-verify.py")
MARKER = VERIFY.FORM_VERIFIED_MARKER
UID = "f0150000cafe"

TEST_REAL = ("import unittest\n\n\nclass Present(unittest.TestCase):\n"
             "    def test_ok(self):\n        self.assertTrue(True)\n\n\n"
             "if __name__ == '__main__':\n    unittest.main()\n")
TEST_EMPTY = ("import unittest\n\n\nclass Empty(unittest.TestCase):\n    pass\n\n\n"
              "if __name__ == '__main__':\n    unittest.main()\n")
TEST_FAILING = ("import unittest\n\n\nclass Broken(unittest.TestCase):\n"
                "    def test_no(self):\n        self.assertTrue(False)\n\n\n"
                "if __name__ == '__main__':\n    unittest.main()\n")

RUN_PRESENT = "python3 -B vault/tools/tests/test_real.py Present"


def _env() -> dict:
    """No GIT_* variables: a fixture that inherits GIT_DIR acts on the shared checkout."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=fixture",
                           "-c", "user.email=fixture@example.invalid",
                           "-c", "commit.gpgsign=false", *args],
                          env=_env(), capture_output=True, text=True, check=True).stdout


def criterion(cid: str, command: str, evidence: str = "run 2026-09-19 before the lock, green",
              control: str = None, control_expect: str = None, method: str = "automated") -> dict:
    verify = {"method": method, "command": command, "evidence": evidence}
    if control is not None:
        verify["control"] = control
    if control_expect is not None:
        verify["control_expect"] = control_expect
    return {"id": cid, "behavior": "b", "verify": verify}


def fingerprint(root: Path) -> str:
    """Every byte of the shared tree outside `.git`, plus git's own view of it."""
    h = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if ".git" not in p.relative_to(root).parts):
        h.update(str(path.relative_to(root)).encode())
        if path.is_file():
            h.update(path.read_bytes())
    h.update(_git(root, "status", "--porcelain=v1", "-uall", "--ignored").encode())
    return h.hexdigest()


class _Studio(unittest.TestCase):
    """A throwaway Studio that is a real git repository, and a scratch space outside it."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tropo-verify-studio-")
        self._scratch = tempfile.TemporaryDirectory(prefix="tropo-verify-scratch-")
        self.root = Path(self._tmp.name) / "studio"
        self.scratch = Path(self._scratch.name)
        self.sentinel = Path(self._tmp.name) / "sentinel-the-command-ran"
        tests = self.root / "vault" / "tools" / "tests"
        tests.mkdir(parents=True)
        (self.root / "vault" / "files").mkdir(parents=True)
        (tests / "test_real.py").write_text(TEST_REAL, encoding="utf-8")
        (tests / "test_empty.py").write_text(TEST_EMPTY, encoding="utf-8")
        (tests / "test_failing.py").write_text(TEST_FAILING, encoding="utf-8")
        _git(self.root, "init", "-q")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "fixture studio")

    def tearDown(self) -> None:
        subprocess.run(["git", "-C", str(self.root), "worktree", "prune"], env=_env(),
                       capture_output=True)
        self._scratch.cleanup()
        self._tmp.cleanup()

    def spec(self, criteria: list, author: str = "argus-a186", extra: dict = None) -> None:
        """Write the dev-spec and COMMIT it: worktrees are made from commits."""
        fm = {"uid": UID, "type": "dev-spec", "status": "locked", "author": author,
              "capsule_version": "1.12",
              "committed_substrate": [{"target": "x", "change_class": "NEW",
                                       "description": "d"}],
              "acceptance_criteria": criteria}
        fm.update(extra or {})
        path = self.root / "vault" / "files" / f"a-spec-{UID}.md"
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# spec\n",
                        encoding="utf-8")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "spec")

    def verify(self, cid: str = None, commit: str = None, timeout: float = 60,
               as_slug: str = "metis") -> dict:
        return VERIFY.verify_spec(self.root, UID, as_slug, cid, commit, self.scratch,
                                  False, timeout)

    def only(self, report: dict) -> dict:
        self.assertEqual(len(report["results"]), 1, report)
        return report["results"][0]

    def main_exit(self, *extra: str) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return VERIFY.main([UID, "--as", "metis", "--root", str(self.root),
                                "--scratch", str(self.scratch), *extra])

    def registered_worktrees(self) -> list:
        listed = _git(self.root, "worktree", "list", "--porcelain")
        return [ln.split(" ", 1)[1] for ln in listed.splitlines() if ln.startswith("worktree ")]


class WorktreeIsolation(_Studio):
    """AC1. Commands and controls run only in a throwaway worktree, removed by exact path."""

    EDITS_A_TRACKED_FILE = ("printf 'X' >> vault/tools/tests/test_real.py && "
                            "tail -c 1 vault/tools/tests/test_real.py && echo && " + RUN_PRESENT)

    def test_a_command_that_edits_a_tracked_file_leaves_the_shared_tree_byte_identical(self):
        self.spec([criterion("AC1", self.EDITS_A_TRACKED_FILE)])
        before = fingerprint(self.root)
        result = self.only(self.verify())
        self.assertEqual(fingerprint(self.root), before,
                         "the shared tree changed: the command did not run in a worktree")
        run = result["command_run"]
        self.assertIn("X", run["tail"], "the edit must have happened, in the worktree")
        self.assertEqual(run["verdict"], VERIFY.PASS)
        self.assertNotEqual(Path(run["worktree"]).resolve(), self.root.resolve())
        self.assertEqual(result["worktrees_removed"], [True])
        self.assertFalse(Path(run["worktree"]).exists())
        self.assertEqual(self.registered_worktrees(), [str(self.root.resolve())])

    def test_the_fingerprint_sees_an_edit_when_the_run_is_in_the_shared_tree(self):
        """The control for the test above: 'just this once, in the shared tree'.

        The same command, pointed at the shared tree, must move the fingerprint.
        If it did not, the test above would be green for any tool at all.
        """
        self.spec([criterion("AC1", self.EDITS_A_TRACKED_FILE)])
        before = fingerprint(self.root)
        real_run_in = VERIFY.run_in
        with mock.patch.object(VERIFY, "run_in",
                               lambda wt, cmd, timeout: real_run_in(self.root, cmd, timeout)):
            self.verify()
        self.assertNotEqual(fingerprint(self.root), before)

    def test_a_worktree_that_cannot_be_made_refuses_and_runs_nothing(self):
        self.spec([criterion("AC1", f"touch {self.sentinel} && " + RUN_PRESENT)])
        self.assertEqual(self.main_exit("--commit", "0" * 40), VERIFY.EXIT_REFUSED)
        self.assertFalse(self.sentinel.exists(), "a refusal ran the command")
        self.assertEqual(self.registered_worktrees(), [str(self.root.resolve())])

    def test_the_worktree_is_removed_after_an_interrupted_run(self):
        self.spec([criterion("AC1", "sleep 30")])
        result = self.only(self.verify(timeout=1))
        self.assertEqual(result["verdict"], VERIFY.INTERRUPTED)
        self.assertEqual(result["worktrees_removed"], [True])
        self.assertFalse(Path(result["command_run"]["worktree"]).exists())

    def test_a_git_dir_in_the_callers_environment_does_not_steer_the_run(self):
        """GIT_DIR or GIT_WORK_TREE inherited from the caller would point git at a
        different checkout, which is how a fixture once flipped this Studio's
        checkout bare for forty minutes (studio memory f0158f934b60). The scrub was
        unpinned: metis-g140 dropped it in her V1 run and all 25 tests stayed
        green. This is the test she handed back."""
        self.spec([criterion("AC1", self.EDITS_A_TRACKED_FILE)])
        clean = self.only(self.verify())
        decoy = Path(self._tmp.name) / "decoy.git"
        before = fingerprint(self.root)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(decoy), "GIT_WORK_TREE": str(self.root)}):
            steered = self.only(self.verify())
        self.assertEqual(steered["command_run"]["verdict"], clean["command_run"]["verdict"])
        self.assertEqual(steered["worktrees_removed"], [True])
        self.assertEqual(fingerprint(self.root), before)
        self.assertFalse(decoy.exists(), "git was steered to the caller's GIT_DIR")

    def test_a_scratch_space_inside_the_shared_tree_is_refused(self):
        self.spec([criterion("AC1", RUN_PRESENT)])
        with self.assertRaises(VERIFY.Refused):
            VERIFY.verify_spec(self.root, UID, "metis", None, None,
                               self.root / "scratch", False, 60)


class VerdictFromBytes(_Studio):
    """AC2. The verdict is read from what the process did, never from its words."""

    def test_ran_zero_is_vacuous_where_a_real_pass_is_pass_though_both_can_exit_zero(self):
        self.spec([criterion("AC1", "python3 -B vault/tools/tests/test_empty.py"),
                   criterion("AC2", RUN_PRESENT)])
        empty, real = self.verify()["results"]
        self.assertEqual(empty["command_run"]["ran"], 0)
        self.assertEqual(empty["verdict"], VERIFY.VACUOUS)
        self.assertEqual(real["command_run"]["ran"], 1)
        self.assertEqual(real["command_run"]["verdict"], VERIFY.PASS)

    def test_a_nonzero_exit_is_fail(self):
        self.spec([criterion("AC1", "python3 -B vault/tools/tests/test_failing.py")])
        result = self.only(self.verify())
        self.assertEqual(result["verdict"], VERIFY.FAIL)
        self.assertEqual(result["command_run"]["exit_code"], 1)

    def test_a_killed_run_is_interrupted_not_fail(self):
        self.spec([criterion("AC1", "sleep 30")])
        result = self.only(self.verify(timeout=1))
        self.assertEqual(result["verdict"], VERIFY.INTERRUPTED)
        self.assertIsNone(result["command_run"]["exit_code"])

    def test_the_bytes_are_recorded_and_the_clock_is_read_around_the_process(self):
        self.spec([criterion("AC1", "sleep 1 && " + RUN_PRESENT)])
        run = self.only(self.verify())["command_run"]
        self.assertEqual(run["exit_code"], 0)
        self.assertRegex(run["ran_line"], r"^Ran 1 test in ")
        self.assertGreaterEqual(run["wall_seconds"], 1.0)
        self.assertRegex(run["output_sha256"], r"^[0-9a-f]{64}$")
        self.assertIn("OK", run["tail"])

    def test_the_verdict_table(self):
        v = VERIFY.verdict_from_bytes
        self.assertEqual(v(0, False, 3), VERIFY.PASS)
        self.assertEqual(v(0, False, 0), VERIFY.VACUOUS)
        self.assertEqual(v(5, False, 0), VERIFY.VACUOUS, "Ran 0 is vacuous whatever the exit")
        self.assertEqual(v(1, False, 3), VERIFY.FAIL)
        self.assertEqual(v(None, True, None), VERIFY.INTERRUPTED)
        self.assertEqual(v(0, False, None), VERIFY.PASS,
                         "no count: a pass on exit code, recorded with ran None")

    def test_a_shell_that_CANNOT_EXECUTE_is_not_a_failing_test(self):
        """127 and 126 are nonzero exits that mean the OPPOSITE of a failure.

        Reading them as FAIL produced a real false pass on fe6cd3c99
        (metis-g141): AC4's control script was not yet committed, so it did not
        exist in the throwaway worktree, exited 127, was read as "failed as
        declared" and the criterion displayed `pass` on a control that had
        never run. A verification tool that reports pass on a check which did
        not execute is carrying the worst defect it can carry.
        """
        v = VERIFY.verdict_from_bytes
        self.assertEqual(v(127, False, None), VERIFY.NOT_RUN,
                         "command not found read as a failing test")
        self.assertEqual(v(126, False, None), VERIFY.NOT_RUN,
                         "not executable read as a failing test")

    def test_THE_CONTROL_an_ordinary_failure_is_still_a_failure(self):
        """The discriminating half. A cure that turned every nonzero exit into
        not-run would pass the two assertions above and destroy the tool: a
        genuinely failing test would stop being a failure."""
        v = VERIFY.verdict_from_bytes
        self.assertEqual(v(1, False, 3), VERIFY.FAIL)
        self.assertEqual(v(2, False, 3), VERIFY.FAIL)
        self.assertEqual(v(5, False, 0), VERIFY.VACUOUS)

    def test_several_suites_in_one_command_are_summed(self):
        out = "Ran 2 tests in 0.1s\n\nOK\nRan 3 tests in 0.2s\n\nOK\n"
        self.assertEqual(VERIFY.count_tests(out)[0], 5)
        self.assertEqual(VERIFY.count_tests("no tests ran in 0.01s")[0], 0)
        self.assertEqual(VERIFY.count_tests("registry is current\n")[0], None)


#: One test that runs, one that declares itself unbuilt. The shape of slice 2's
#: AC13 (talos-t87), which exited 0 and printed `OK (skipped=1)`.
TEST_ONE_SKIPPED = ("import unittest\n\n\nclass Half(unittest.TestCase):\n"
                    "    def test_built(self):\n        self.assertTrue(True)\n\n"
                    "    def test_never_built(self):\n"
                    "        self.skipTest('the binding capture is not reachable from this fixture')\n\n\n"
                    "if __name__ == '__main__':\n    unittest.main()\n")
TEST_ALL_SKIPPED = TEST_ONE_SKIPPED.replace("        self.assertTrue(True)\n",
                                            "        self.skipTest('also unbuilt')\n")
RUN_HALF = "python3 -B vault/tools/tests/test_half.py Half"


def failing_same_subject(filename, command):
    """Flip an assertion in the very file the criterion executes, then run it."""
    script = ("from pathlib import Path; p=Path('vault/tools/tests/" + filename + "'); "
              "s=p.read_text(); assert 'self.assertTrue(True)' in s; "
              "p.write_text(s.replace('self.assertTrue(True)', 'self.assertTrue(False)'))")
    return "python3 -c " + shlex.quote(script) + " && " + command


FAIL_HALF = failing_same_subject("test_half.py", RUN_HALF)
FAIL_PRESENT = failing_same_subject("test_real.py", RUN_PRESENT)


class ASkipIsNotAPass(_Studio):
    """f0152dd99f6d (metis-g141). `OK (skipped=1)` exits 0 and counts the skipped
    test in `Ran N`, so this tool read it as the same verdict as `OK`.

    Colliding state: a run whose binding case never executed prints the same
    exit code and the same count as a run where it passed. talos-t87 had to put
    the caveat in a headline by hand because the instrument could not see it.
    """

    def half(self, body: str) -> None:
        (self.root / "vault" / "tools" / "tests" / "test_half.py").write_text(body, encoding="utf-8")

    def test_the_verdict_table_for_skips(self):
        v = VERIFY.verdict_from_bytes
        self.assertEqual(v(0, False, 3, 1), VERIFY.PARTIAL)
        self.assertEqual(v(0, False, 3, 0), VERIFY.PASS)
        self.assertEqual(v(0, False, 3, 3), VERIFY.VACUOUS, "every test skipped executed nothing")
        self.assertEqual(v(1, False, 3, 1), VERIFY.FAIL, "failed AND skipped is a failure")
        self.assertEqual(v(0, False, None, 0), VERIFY.PASS, "an uncounted command is unchanged")

    def test_the_skip_count_is_read_from_the_runners_own_summary(self):
        c = VERIFY.count_skipped
        self.assertEqual(c("Ran 3 tests in 36.3s\n\nOK (skipped=1)\n"), 1)
        self.assertEqual(c("Ran 3 tests in 1s\n\nFAILED (failures=1, skipped=2)\n"), 2)
        self.assertEqual(c("Ran 2 tests in 1s\n\nOK (skipped=1)\nRan 2 tests in 1s\n\nOK (skipped=1)\n"), 2)
        self.assertEqual(c("Ran 3 tests in 1s\n\nOK\n"), 0)
        self.assertEqual(c("===== 4 passed, 2 skipped in 0.1s =====\n"), 2)
        # A unittest run whose OUTPUT merely mentions the word is not a skip.
        self.assertEqual(c("note: 7 skipped rows in the log\nRan 1 test in 0.1s\n\nOK\n"), 0)

    def test_a_real_skipped_test_makes_the_criterion_partial_and_says_how_many(self):
        self.half(TEST_ONE_SKIPPED)
        self.spec([criterion("AC1", RUN_HALF, control=FAIL_HALF, control_expect="fail")])
        result = self.only(self.verify())
        self.assertEqual(result["verdict"], VERIFY.PARTIAL)
        self.assertEqual((result["command_run"]["ran"], result["command_run"]["skipped"]), (2, 1))
        self.assertIn("1 of 2 test(s) were SKIPPED", result["rationale"])
        self.assertIsNone(result["control_run"], "a partial command is not a pass, so no control runs")

    def test_THE_CONTROL_unskip_it_and_the_same_criterion_passes(self):
        """metis-g141's second half: the partial must be caused by the skip and by
        nothing else. Same file, same command, same control, the skip replaced
        by an assertion."""
        self.half(TEST_ONE_SKIPPED.replace(
            "        self.skipTest('the binding capture is not reachable from this fixture')\n",
            "        self.assertTrue(True)\n"))
        self.spec([criterion("AC1", RUN_HALF, control=FAIL_HALF, control_expect="fail")])
        self.assertEqual(self.only(self.verify())["verdict"], VERIFY.PASS)

    def test_every_test_skipped_is_vacuous_not_partial(self):
        self.half(TEST_ALL_SKIPPED)
        self.spec([criterion("AC1", RUN_HALF)])
        result = self.only(self.verify())
        self.assertEqual(result["verdict"], VERIFY.VACUOUS)
        self.assertIn("all 2 counted test(s) were SKIPPED", result["rationale"])

    def test_a_partial_is_never_an_overall_pass_and_is_named_in_the_receipt(self):
        self.half(TEST_ONE_SKIPPED)
        self.spec([criterion("AC1", RUN_PRESENT, control=FAIL_PRESENT, control_expect="fail"),
                   criterion("AC2", RUN_HALF, control=FAIL_HALF, control_expect="fail")])
        report = self.verify()
        verdicts = {r["criterion"]: r["verdict"] for r in report["results"]}
        self.assertEqual(verdicts, {"AC1": VERIFY.PASS, "AC2": VERIFY.PARTIAL})
        self.assertEqual(VERIFY.VR.rollup([{"verdict": v} for v in verdicts.values()]), "partial")

    def test_bare_false_is_still_blind_without_a_test_failure(self):
        self.spec([criterion("AC1", RUN_PRESENT, control="false", control_expect="fail")])
        self.assertEqual(self.only(self.verify())["verdict"], VERIFY.BLIND)


class CriteriaAndCodeComeFromTheSameTree(_Studio):
    """f015c9eb85e0 (metis-g142). The criteria were read from the SHARED WORKING TREE and
    the code was run at `--commit`: one run, two readers, and a receipt that recorded only
    the commit. She measured a `pass ... at 758fc7932064` whose commit's spec did not
    contain the control it claimed to have run.

    Colliding state: a working tree that happens to equal the commit prints the same
    receipt either way, which is why this passed every test written before it. Each test
    below makes the two trees DISAGREE on purpose.
    """

    CONTROL = "python3 -B vault/tools/tests/test_failing.py Broken"

    def rewrite_spec_in_the_working_tree(self, criteria: list) -> None:
        """Edit the spec on disk and do NOT commit — a verifier mid-thought."""
        path = next((self.root / "vault" / "files").glob(f"*{UID}.md"))
        fm = yaml.safe_load(path.read_text(encoding="utf-8").split("\n---", 1)[0].lstrip("-\n"))
        fm["acceptance_criteria"] = criteria
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n\n# spec\n",
                        encoding="utf-8")

    def test_a_control_that_exists_only_in_a_dirty_working_tree_DOES_NOT_RUN(self):
        self.spec([criterion("AC1", RUN_PRESENT)])                       # committed: no control
        self.rewrite_spec_in_the_working_tree(
            [criterion("AC1", RUN_PRESENT, control=self.CONTROL, control_expect="fail")])
        report = self.verify()
        result = self.only(report)
        self.assertEqual(result["verdict"], VERIFY.UNVERIFIED,
                         "the commit declares no control, so nothing at that commit is a pass")
        self.assertIsNone(result["control_run"])
        self.assertTrue(report["spec_source"]["shared_tree_criteria_differ"])

    def test_a_control_that_is_committed_runs_even_when_the_working_tree_lost_it(self):
        self.spec([criterion("AC1", RUN_PRESENT, control=self.CONTROL, control_expect="fail")])
        self.rewrite_spec_in_the_working_tree([criterion("AC1", RUN_PRESENT)])
        report = self.verify()
        result = self.only(report)
        self.assertEqual(result["verdict"], VERIFY.PASS)
        self.assertEqual(result["control_run"]["verdict"], VERIFY.FAIL)
        self.assertTrue(report["spec_source"]["shared_tree_criteria_differ"])

    def test_the_receipt_names_the_exact_bytes_the_criteria_came_from(self):
        self.spec([criterion("AC1", RUN_PRESENT)])
        report = self.verify()
        source = report["spec_source"]
        self.assertEqual(source["read_from"], "commit")
        self.assertFalse(source["shared_tree_criteria_differ"])
        blob = _git(self.root, "rev-parse", f"{report['commit']}:{source['path']}").strip()
        self.assertEqual(source["blob"], blob, "the receipt must be reproducible from itself")
        self.assertIn(UID, _git(self.root, "cat-file", "-p", source["blob"]))

    def test_the_warning_is_printed_where_a_verifier_will_read_it(self):
        self.spec([criterion("AC1", RUN_PRESENT)])
        self.rewrite_spec_in_the_working_tree(
            [criterion("AC1", RUN_PRESENT, control=self.CONTROL, control_expect="fail")])
        rendered = VERIFY._render(self.verify())
        self.assertIn("DID NOT RUN", rendered)
        self.assertIn("AT THE COMMIT", rendered)

    def test_a_spec_that_was_never_committed_is_refused_by_name(self):
        path = self.root / "vault" / "files" / f"a-spec-{UID}.md"
        fm = {"uid": UID, "type": "dev-spec", "status": "locked", "author": "argus-a186",
              "acceptance_criteria": [criterion("AC1", RUN_PRESENT)]}
        path.write_text("---\n" + yaml.safe_dump(fm, sort_keys=False) + "---\n", encoding="utf-8")
        with self.assertRaises(VERIFY.Refused) as caught:
            self.verify()
        self.assertIn("AT COMMIT", str(caught.exception))
        self.assertIn("commit the spec", str(caught.exception))


class EveryVerdictVisitsEveryReader(unittest.TestCase):
    """`not-run` and then `partial` were each added to the tool and not to the
    receipt library one file over. This holds the vocabularies and BOTH
    orderings equal, so the next new verdict is red until it has been everywhere."""

    def test_the_receipt_library_knows_every_verdict_the_tool_can_produce(self):
        self.assertEqual(set(VERIFY.VERDICTS) - set(VERIFY.VR.VERDICTS), set())

    def test_both_worst_first_orderings_rank_every_non_pass_verdict(self):
        non_pass = set(VERIFY.VERDICTS) - {VERIFY.PASS}
        self.assertEqual(non_pass - set(VERIFY._SEVERITY), set(), "tropo-verify._SEVERITY")
        self.assertEqual(non_pass - set(VERIFY.VR._ROLLUP_ORDER), set(), "verification_receipt._ROLLUP_ORDER")

    def test_the_two_orderings_agree_on_the_verdicts_they_share(self):
        shared = [v for v in VERIFY.VR._ROLLUP_ORDER if v in VERIFY._SEVERITY]
        self.assertEqual(shared, [v for v in VERIFY._SEVERITY if v in shared])


class ControlMustChangeVerdict(_Studio):
    """AC3. Only a pass whose control produced control_expect is a pass."""

    # The first version of this control appended `raise SystemExit(3)` to the
    # file, AFTER `unittest.main()`, which exits first: the line never ran, the
    # control passed, and the tool rightly called the criterion blind. The
    # author's control was the inert one, in the suite written to catch inert
    # controls (argus-a187, 2026-09-19). This one breaks the assertion itself.
    BREAKS_THE_TEST = ("python3 -c \"import pathlib; p = pathlib.Path('vault/tools/tests/test_real.py'); "
                       "p.write_text(p.read_text().replace('assertTrue(True)', 'assertTrue(False)'))\" && "
                       + RUN_PRESENT)

    def test_an_inert_control_makes_the_criterion_blind(self):
        self.spec([criterion("AC1", RUN_PRESENT, control="true && " + RUN_PRESENT)])
        result = self.only(self.verify())
        self.assertEqual(result["control_run"]["verdict"], VERIFY.PASS)
        self.assertEqual(result["verdict"], VERIFY.BLIND)

    def test_a_working_control_makes_the_pass_a_pass(self):
        self.spec([criterion("AC1", RUN_PRESENT, control=self.BREAKS_THE_TEST)])
        result = self.only(self.verify())
        self.assertEqual(result["control_run"]["verdict"], VERIFY.FAIL)
        self.assertEqual(result["verdict"], VERIFY.PASS)

    def test_no_control_is_unverified(self):
        self.spec([criterion("AC1", RUN_PRESENT)])
        result = self.only(self.verify())
        self.assertEqual(result["command_run"]["verdict"], VERIFY.PASS)
        self.assertEqual(result["verdict"], VERIFY.UNVERIFIED)

    def test_the_control_runs_in_its_own_fresh_worktree(self):
        self.spec([criterion("AC1", RUN_PRESENT, control=self.BREAKS_THE_TEST)])
        before = fingerprint(self.root)
        result = self.only(self.verify())
        self.assertNotEqual(result["command_run"]["worktree"], result["control_run"]["worktree"])
        self.assertEqual(result["worktrees_removed"], [True, True])
        self.assertEqual(fingerprint(self.root), before, "the control's mutation reached the shared tree")

    def test_control_expect_is_honoured(self):
        self.spec([criterion("AC1", RUN_PRESENT,
                             control="python3 -B vault/tools/tests/test_empty.py",
                             control_expect="vacuous")])
        self.assertEqual(self.only(self.verify())["verdict"], VERIFY.PASS)

    def test_a_control_that_produces_something_else_is_not_a_pass(self):
        self.spec([criterion("AC1", RUN_PRESENT,
                             control="python3 -B vault/tools/tests/test_empty.py")])
        result = self.only(self.verify())
        self.assertEqual(result["control_run"]["verdict"], VERIFY.VACUOUS)
        self.assertEqual(result["verdict"], VERIFY.UNVERIFIED)

    def test_a_failing_command_is_fail_and_its_control_is_not_run(self):
        self.spec([criterion("AC1", "python3 -B vault/tools/tests/test_failing.py",
                             control=self.BREAKS_THE_TEST)])
        result = self.only(self.verify())
        self.assertEqual(result["verdict"], VERIFY.FAIL)
        self.assertIsNone(result["control_run"])


class RefuseTheUnrunnable(_Studio):
    """AC4. What cannot run as written refuses by name, with no run and no receipt."""

    def test_a_class_the_file_lacks_refuses_by_name_and_is_not_a_fail(self):
        self.spec([criterion("AC1", f"touch {self.sentinel} && "
                                    "python3 -B vault/tools/tests/test_real.py Missing")])
        result = self.only(self.verify())
        self.assertTrue(result["refused"])
        self.assertIsNone(result["verdict"], "a refusal is not a verdict")
        self.assertIn("PHANTOM-NAME", result["rationale"])
        self.assertIn("Missing", result["rationale"])
        self.assertIsNone(result["command_run"])
        self.assertFalse(self.sentinel.exists(), "a refused criterion ran")
        self.assertEqual(self.main_exit(), VERIFY.EXIT_REFUSED)

    def test_without_the_resolver_the_same_criterion_reads_as_a_failing_test(self):
        """The control: remove the refusal, and the loader error becomes a `fail` verdict.

        That is the state the criterion names. A missing class and a broken
        test would print alike, which is why the refusal exists.
        """
        self.spec([criterion("AC1", f"touch {self.sentinel} && "
                                    "python3 -B vault/tools/tests/test_real.py Missing")])
        with mock.patch.object(VERIFY, "unrunnable", lambda *a, **k: []):
            result = self.only(self.verify())
        self.assertFalse(result["refused"])
        self.assertEqual(result["verdict"], VERIFY.FAIL)
        self.assertTrue(self.sentinel.exists())

    def test_a_missing_file_refuses_by_name(self):
        self.spec([criterion("AC1", "python3 -B vault/tools/tests/test_nowhere.py Present")])
        result = self.only(self.verify())
        self.assertTrue(result["refused"])
        self.assertIn("PHANTOM-TARGET", result["rationale"])
        self.assertIn("test_nowhere.py", result["rationale"])

    def test_the_marker_with_nothing_built_is_not_yet_and_runs_nothing(self):
        self.spec([criterion("AC1", f"touch {self.sentinel} && "
                                    "python3 -B vault/tools/tests/test_future.py Future",
                             evidence=MARKER + ". Colliding state: none.")])
        result = self.only(self.verify())
        self.assertFalse(result["refused"])
        self.assertEqual(result["verdict"], VERIFY.NOT_YET)
        self.assertIsNone(result["command_run"])
        self.assertFalse(self.sentinel.exists())

    def test_the_marker_once_built_is_run(self):
        """Read of AC4 recorded for the verifier: the marker defers a run only while what it
        names is unbuilt. Otherwise no v1.12 build criterion could ever be verified,
        since every one carries the marker until its spec closes."""
        self.spec([criterion("AC1", RUN_PRESENT, evidence=MARKER + ".")])
        result = self.only(self.verify())
        self.assertEqual(result["command_run"]["verdict"], VERIFY.PASS)

    def test_a_manual_criterion_is_refused_not_run(self):
        self.spec([criterion("AC1", RUN_PRESENT, method="manual")])
        self.assertTrue(self.only(self.verify())["refused"])

    def test_the_resolver_is_the_checkers_own_imported_not_copied(self):
        self.assertEqual(Path(VERIFY.CHECKER.__file__).resolve(),
                         (TOOLS / "tropo-check-spec-verifiability.py").resolve())
        self.spec([criterion("AC1", RUN_PRESENT)])
        with mock.patch.object(VERIFY.CHECKER, "check_spec",
                               side_effect=VERIFY.Operational("resolver called")) as spy:
            with self.assertRaises(VERIFY.Operational):
                self.verify()
        spy.assert_called_once()


ACTIVATION = "f0150000ac71"
RUN_UID = "f0150000a0a1"
VERIFY_STEP = "0b6b244c"


class ReceiptInTheRunJournal(_Studio):
    """AC5. One receipt, through the one constructor, into the spec's own run journal."""

    def with_run(self, criteria: list, declared: bool = True, author: str = "argus-a186") -> Path:
        """A spec with a real activation link, its pipeline-run record, and its run journal.

        The run is found the way tropo-close-dev finds it: spec ->
        dev_spec_activation_uid -> the pipeline-run that activation authored ->
        its folder under vault/pipeline-runs.
        """
        self.spec(criteria, author=author, extra={"dev_spec_activation_uid": ACTIVATION})
        record = self.root / "vault" / "files" / f"dev-pipeline-run-{RUN_UID}.md"
        record.write_text("---\n" + yaml.safe_dump({
            "uid": RUN_UID, "type": "pipeline-run", "substrate_authored_by": ACTIVATION,
        }) + "---\n\n# run\n", encoding="utf-8")
        folder = self.root / "vault" / "pipeline-runs" / f"dev-pipeline-{RUN_UID}-2026-09-19"
        folder.mkdir(parents=True)
        rows = [{"event": "run_created", "ts": "2026-09-19T00:00:00Z", "span_id": "s0"}]
        if declared:
            rows.append({"event": "step_declared", "ts": "2026-09-19T00:00:01Z",
                         "step": VERIFY_STEP, "span_id": "s1",
                         "data": {"step_id": VERIFY_STEP, "verification_class": True}})
        (folder / "run.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows),
                                          encoding="utf-8")
        return folder / "run.jsonl"

    @staticmethod
    def receipts(journal: Path) -> list:
        return [e for e in map(json.loads, journal.read_text().splitlines())
                if e.get("event") == "verification_receipt"]

    WORKING_CONTROL = ControlMustChangeVerdict.BREAKS_THE_TEST

    def test_the_receipt_in_the_journal_is_the_constructors_own_output(self):
        """Colliding state: a receipt built by hand in the reader's shape reads the same
        as one from the constructor. The sentinel can only arrive through the constructor."""
        journal = self.with_run([criterion("AC1", RUN_PRESENT, control=self.WORKING_CONTROL)])
        sentinel = {"verdict": "pass", "sentinel": "built by the constructor, nowhere else"}
        with mock.patch.object(VERIFY.VR, "build", return_value=sentinel) as built:
            report = self.verify()
        built.assert_called_once()
        self.assertTrue(report["receipt"].startswith("written"), report["receipt"])
        [receipt] = self.receipts(journal)
        self.assertEqual(receipt["data"], sentinel)
        self.assertEqual(receipt["step"], VERIFY_STEP)
        self.assertEqual(receipt["trace_id"], ACTIVATION)

    def test_the_receipt_carries_verdicts_verifier_tree_and_bytes(self):
        journal = self.with_run([criterion("AC1", RUN_PRESENT, control=self.WORKING_CONTROL)])
        # The shared tree is dirty, as it is whenever other agents are working. The
        # colliding state: a clean shared tree at the same commit would read the same
        # as the worktree, so a tool that stamped the shared tree would pass unseen.
        with (self.root / "vault" / "tools" / "tests" / "test_real.py").open("a") as fh:
            fh.write("\n# another agent's work in progress\n")
        report = self.verify()
        [receipt] = self.receipts(journal)
        data = receipt["data"]
        self.assertEqual(data["verdict"], VERIFY.PASS)
        self.assertEqual(data["per_criterion"],
                         [{"criterion": "AC1", "verdict": "pass",
                           "rationale": report["results"][0]["rationale"]}])
        self.assertEqual(data["verifier"], "metis")
        self.assertEqual(data["verifier_role_resolved"], "tropo-verify")
        self.assertEqual(data["tested_commit_sha"], report["commit"],
                         "the receipt must name the worktree's commit, not the shared tree's state")
        self.assertEqual(data["tested_tree_state"], "clean")
        run = data["tropo_verify"]["runs"][0]
        self.assertRegex(run["command"]["output_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(run["control_run"]["verdict"], VERIFY.FAIL)
        self.assertNotIn("worktree", run["command"], "a removed scratch path names nothing")

    def test_a_run_of_some_criteria_never_writes_an_overall_pass(self):
        """The runtime verifies a step on ANY receipt whose verdict is pass, so a
        one-of-two run that wrote pass would verify the whole step on half the evidence."""
        journal = self.with_run([criterion("AC1", RUN_PRESENT, control=self.WORKING_CONTROL),
                                 criterion("AC2", RUN_PRESENT, control=self.WORKING_CONTROL)])
        self.verify(cid="AC1")
        [receipt] = self.receipts(journal)
        self.assertEqual(receipt["data"]["per_criterion"][0]["verdict"], VERIFY.PASS)
        self.assertNotEqual(receipt["data"]["verdict"], VERIFY.PASS)
        self.assertEqual(receipt["data"]["rubric_scores"]["exit_criteria_coverage"], 0.5)

    def test_the_verifier_on_the_authors_line_is_warned_and_still_written(self):
        journal = self.with_run([criterion("AC1", RUN_PRESENT, control=self.WORKING_CONTROL)],
                                author="metis-g139")
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            VERIFY.main([UID, "--as", "metis", "--root", str(self.root),
                         "--scratch", str(self.scratch)])
        self.assertIn("WARN: the verifier (metis) is the author's line", out.getvalue())
        [receipt] = self.receipts(journal)
        self.assertTrue(receipt["data"]["verifier_is_author_line"])

    def test_a_run_that_never_declared_the_step_gets_nothing_and_is_told_why(self):
        journal = self.with_run([criterion("AC1", RUN_PRESENT, control=self.WORKING_CONTROL)],
                                declared=False)
        before = journal.read_bytes()
        report = self.verify()
        self.assertIn("has not declared the verify-dev-spec step", report["receipt"])
        self.assertIn(f"--activation-uid {ACTIVATION} bootstrap", report["receipt"],
                      "the refusal must name the cure, not only the gap")
        self.assertEqual(journal.read_bytes(), before,
                         "a receipt in a lock seed's journal would block its bootstrap for good")

    def test_every_criterion_refused_writes_nothing(self):
        journal = self.with_run([criterion("AC1", "python3 -B vault/tools/tests/test_real.py Missing")])
        before = journal.read_bytes()
        report = self.verify()
        self.assertIn("nothing ran to record", report["receipt"])
        self.assertEqual(journal.read_bytes(), before)


NEW_VERDICTS = ("vacuous", "blind", "unverified", "not-yet", "interrupted", "not-run", "partial")


class NewVerdictsNeverReadGreen(unittest.TestCase):
    """AC6. Every reader that decides green counts only `pass` as a pass.

    Colliding state: a reader that treats any non-fail verdict as pass reads
    `blind` as green. Each reader below is fed each new verdict and must answer
    not-pass. The census of which readers decide green, and why the re-declare
    guards and the release and signoff readers are not among them, is
    agents/argus/.tropo-capsule/workspace/a187/v2-part2-census.md.
    """

    ENGINE = TOOLS / "9e7003b1.py"

    @classmethod
    def setUpClass(cls):
        cls.engine = _load("engine_9e7003b1_for_ac6", cls.ENGINE)
        cls.source = cls.ENGINE.read_text(encoding="utf-8")

    def test_the_rollup_reads_every_new_verdict_as_not_pass(self):
        for v in NEW_VERDICTS:
            with self.subTest(verdict=v):
                self.assertEqual(VERIFY.VR.rollup([{"verdict": "pass"}, {"verdict": v}]), v)
                self.assertNotEqual(VERIFY.VR.rollup([{"verdict": v}]), "pass")
        self.assertEqual(VERIFY.VR.rollup([{"verdict": "pass"}, {"verdict": "maybe"}]),
                         "unverified", "a verdict nobody knows is not a pass")

    def test_the_rollup_keeps_what_the_runtime_verdicts_always_meant(self):
        r = VERIFY.VR.rollup
        self.assertEqual(r([]), "pass")
        self.assertEqual(r([{"verdict": "pass"}, {"verdict": "pass"}]), "pass")
        self.assertEqual(r([{"verdict": "pass"}, {"verdict": "fail"}]), "fail")
        self.assertEqual(r([{"verdict": "fail"}, {"verdict": "error"}]), "error")

    def test_both_runtime_rollups_are_the_shared_one(self):
        """verify-step and the close recompute each rolled up by hand, starting at pass."""
        self.assertEqual(self.source.count("verdict = _vr.rollup(per_criterion)"), 2)
        old = ('verdict = "pass"\n', 'if any(p["verdict"] == "error" for p in per_criterion):')
        lines = self.source.splitlines(keepends=True)
        hand_rolled = [i for i, ln in enumerate(lines[:-1])
                       if ln.strip() == old[0].strip() and old[1] in lines[i + 1]]
        self.assertEqual(hand_rolled, [], "a hand-written roll-up that starts at pass is back")

    def test_the_state_fold_verifies_a_step_only_on_a_pass_receipt(self):
        declared = {"event": "step_declared", "step": "s1", "span_id": "a",
                    "data": {"step_id": "s1", "verification_class": True}}
        completed = {"event": "step_completed", "step": "s1", "span_id": "b", "data": {}}
        for v in NEW_VERDICTS:
            with self.subTest(verdict=v):
                receipt = {"event": "verification_receipt", "step": "s1", "span_id": "c",
                           "data": {"verifier_role_resolved": "tropo-verify", "verdict": v,
                                    "per_criterion": []}}
                state = self.engine.derive_state([declared, completed, receipt])
                self.assertNotEqual(state["step_status"].get("s1"), "verified")
        passing = dict(receipt, data=dict(receipt["data"], verdict="pass"))
        self.assertEqual(self.engine.derive_state([declared, completed, passing])
                         ["step_status"].get("s1"), "verified", "the control: pass does verify")

    def test_terminal_revalidation_and_the_completion_report_count_only_pass(self):
        """Both readers are inline, so the assertion is on the one expression each
        decides by; changing either to a not-fail test turns this red."""
        self.assertIn('if all(p["verdict"] == "pass" for p in per_criterion):', self.source)
        self.assertIn('elif verdict == "pass":', self.source)

    def test_every_emit_passes_the_one_constructor(self):
        s = self.source
        adapter = s[s.index("def stamp_tested_tree("):]
        adapter = adapter[:adapter.index("\ndef ")]
        self.assertIn("_vr.stamp(data, root=VAULT_ROOT, subject=subject)", adapter)
        self.assertEqual(s.count("stamp_tested_tree("), 7, "the definition plus six emit sites")

    def test_stamp_refuses_a_receipt_it_cannot_read_and_warns_on_an_unknown_verdict(self):
        with self.assertRaises(VERIFY.VR.ReceiptShapeError):
            VERIFY.VR.stamp({"verdict": "pass", "verifier_role_resolved": "x", "per_criterion": []},
                            subject="t", identity=VERIFY.tested_tree.TreeIdentity("a" * 40, "clean"))
        seen = []
        data = VERIFY.VR.stamp({"verifier_role_resolved": "x", "verdict": "maybe", "per_criterion": []},
                               subject="t", identity=VERIFY.tested_tree.TreeIdentity("a" * 40, "clean"),
                               warn=seen.append)
        self.assertEqual(data["tested_commit_sha"], "a" * 40)
        self.assertTrue(any("is not one this Studio knows" in m for m in seen))
        self.assertFalse(VERIFY.VR.is_pass(data))


class ShowAndClose(_Studio):
    """AC7. --show and the close print the same split: a receipt, or prose only.

    Colliding state: 'no receipt' and 'a receipt the reader could not parse' both
    print nothing in a naive reader, and the engine's own journal reader is that
    naive reader (it skips a line it cannot parse). The test plants an unparseable
    line and requires it named.
    """

    with_run = ReceiptInTheRunJournal.with_run
    receipts = staticmethod(ReceiptInTheRunJournal.receipts)
    TWO = [criterion("AC1", RUN_PRESENT, control=ControlMustChangeVerdict.BREAKS_THE_TEST),
           criterion("AC2", RUN_PRESENT, control=ControlMustChangeVerdict.BREAKS_THE_TEST)]

    def close_dev(self):
        return VERIFY._load_by_path("tropo_close_dev_for_verify", TOOLS / "tropo-close-dev.py")

    def test_show_names_each_criterion_receipt_or_prose(self):
        self.with_run(self.TWO)
        self.verify(cid="AC1")
        shown = VERIFY.show(self.root, UID)
        self.assertEqual(shown["by_criterion"]["AC1"]["verdict"], VERIFY.PASS)
        self.assertEqual(shown["by_criterion"]["AC1"]["verifier"], "metis")
        self.assertIsNone(shown["by_criterion"]["AC2"])
        text = VERIFY.render_show(shown)
        self.assertIn("AC2    prose only", text)
        self.assertEqual(shown["unreadable"], [])

    def test_an_unparseable_line_is_named_where_the_engine_reader_is_silent(self):
        journal = self.with_run(self.TWO)
        self.verify(cid="AC1")
        engine = VERIFY._load_by_path("engine_9e7003b1_for_verify", TOOLS / "9e7003b1.py")
        before = len(engine.read_events(journal.parent))
        with journal.open("a") as fh:
            fh.write('{"event": "verification_receipt", "data": {"per_criterion": [{"criterion": "AC2"\n')
        self.assertEqual(len(engine.read_events(journal.parent)), before,
                         "the colliding state: the engine's reader does not see the torn line")
        shown = VERIFY.show(self.root, UID)
        self.assertEqual(len(shown["unreadable"]), 1)
        self.assertIn("UNREADABLE journal line run.jsonl:", VERIFY.render_show(shown))
        self.assertEqual(self.main_show_exit(), VERIFY.EXIT_NOT_PASS)

    def main_show_exit(self) -> int:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return VERIFY.main([UID, "--show", "--root", str(self.root)])

    #: One unquoted colon in a scalar — the exact byte pattern that did it.
    MALFORMED = ("---\nuid: 'f015dead0001'\ntype: list\n"
                 "list_purpose: v1.100's own build, run as a tracker: the acceptance test\n"
                 "---\n\n# a record nothing can parse\n")

    def plant_malformed_record(self):
        path = self.root / "vault" / "files" / "a-malformed-record-f015dead0001.md"
        path.write_text(self.MALFORMED, encoding="utf-8")
        _git(self.root, "add", "-A")
        _git(self.root, "commit", "-q", "-m", "a record with invalid frontmatter")
        return path

    def test_one_malformed_record_does_not_take_the_view_down_for_every_spec(self):
        """f0155913b62c defect 1, control (1), and it is a real incident.

        argus-a189's own retirement at 08:33:47Z: ONE record with an unquoted
        `list_purpose:` containing ": " raised ScannerError inside the walk over
        vault/files, and `tropo-verify --show` died for ALL ELEVEN of his specs —
        "11 locked spec(s): 11 view-unreadable". argus-a183 had cured the same
        class once before, for activation discovery: "one malformed 2026-05
        journal caused the refusal for every agent".

        Curing the WRITER that produced the scalar was necessary and is NOT this
        cure. A hand edit bypasses every writer, and argus-a190 proved it the
        same morning by typing an unquoted colon into a lock amendment.

        THE ASSERTION IS THAT THE HEALTHY SPEC STILL REPORTS. A view that merely
        stopped crashing while reporting nothing would satisfy "no exception" and
        be the same outage.
        """
        self.with_run(self.TWO)
        self.verify(cid="AC1")
        self.plant_malformed_record()

        shown = VERIFY.show(self.root, UID)
        self.assertEqual(
            shown["by_criterion"]["AC1"]["verdict"], VERIFY.PASS,
            "one malformed record elsewhere in vault/files stopped a HEALTHY "
            "spec's receipt being reported — this is the 11-of-11 outage")

    def test_the_skipped_record_is_NAMED_never_silently_dropped(self):
        """Skipping silently is the other half of the defect.

        Before the cure the cause was only on the view's STDERR and the table
        said `view-unreadable` eleven times without ever saying why. A walk that
        quietly drops records leaves a reader unable to tell "this spec has no
        receipt" from "I could not read the record that holds it".
        """
        self.with_run(self.TWO)
        self.verify(cid="AC1")
        path = self.plant_malformed_record()

        shown = VERIFY.show(self.root, UID)
        skipped = shown.get("skipped_records") or []
        self.assertTrue(skipped, "the view skipped a record and said nothing")
        self.assertTrue(any(path.name in entry[0] for entry in skipped),
                        f"the skipped record was not named: {skipped}")
        text = VERIFY.render_show(shown)
        self.assertIn("SKIPPED RECORD", text)
        self.assertIn(path.name, text,
                      "the rendered view does not name the record a human must fix")

    def test_the_close_prints_the_same_split_and_never_refuses(self):
        journal = self.with_run(self.TWO)
        self.verify(cid="AC1")
        spec = VERIFY.CHECKER._frontmatter(VERIFY.find_spec(self.root, UID))
        with redirect_stdout(io.StringIO()):
            lines = self.close_dev().print_receipt_split(spec, journal.parent)
        self.assertIn("[receipts] AC1: receipted pass from a non-author (metis,", lines[0])
        self.assertEqual(lines[1], "[receipts] AC2: prose only")
        source = (TOOLS / "tropo-close-dev.py").read_text(encoding="utf-8")
        self.assertIn("    print_receipt_split(spec, run_folder)\n", source,
                      "main() must print the split at close")

    def test_show_and_the_close_read_through_one_reader(self):
        journal = self.with_run(self.TWO)
        sentinel = {"by_criterion": {"AC1": {"verdict": "blind", "verifier": "sentinel",
                                             "commit": None, "at": "x:1"}, "AC2": None},
                    "unreadable": []}
        spec = VERIFY.CHECKER._frontmatter(VERIFY.find_spec(self.root, UID))
        with mock.patch.object(VERIFY.VR, "criterion_receipts", return_value=sentinel) as spy:
            shown = VERIFY.show(self.root, UID)
            with redirect_stdout(io.StringIO()):
                lines = self.close_dev().print_receipt_split(spec, journal.parent)
        self.assertEqual(spy.call_count, 2)
        self.assertEqual(shown["by_criterion"]["AC1"]["verifier"], "sentinel")
        self.assertIn("receipt says blind (sentinel)", lines[0])

    def test_the_latest_receipt_for_a_criterion_wins(self):
        """Two receipts name AC1; the later one is what --show and the close report.
        Unpinned until metis-g140's V3 run: 'first receipt wins' stayed 46 green."""
        journal = self.with_run(self.TWO)
        self.verify(cid="AC1")  # an earlier receipt: AC1 pass
        later = {"event": "verification_receipt", "step": VERIFY_STEP, "ts": "2026-09-19T23:59:59Z",
                 "span_id": "later", "data": {"verifier_role_resolved": "tropo-verify",
                                              "verdict": "blind", "verifier": "metis",
                                              "per_criterion": [{"criterion": "AC1", "verdict": "blind",
                                                                 "rationale": "a later run"}]}}
        with journal.open("a") as fh:
            fh.write(json.dumps(later) + "\n")
        shown = VERIFY.show(self.root, UID)
        self.assertEqual(shown["by_criterion"]["AC1"]["verdict"], "blind")

    def test_the_segment_rule_agrees_with_the_engines(self):
        journal = self.with_run(self.TWO)
        folder = journal.parent
        (folder / "run-002.jsonl").write_text(json.dumps({"event": "step_started", "step": "x"}) + "\n")
        (folder / "run-index.json").write_text(json.dumps({"segments": ["run.jsonl", "run-002.jsonl"]}))
        engine = VERIFY._load_by_path("engine_9e7003b1_for_verify", TOOLS / "9e7003b1.py")
        ours = [json.loads(t) for _, _, t in VERIFY.VR.journal_lines(folder)]
        self.assertEqual(ours, engine.read_events(folder))


sys.path.insert(0, str(TOOLS / "tests"))
import test_work_graph_gestures as _G  # noqa: E402  (the runtime harness: real lock, real CLI)

CHAIN_TEST = ("import unittest\n\n\nclass Chain(unittest.TestCase):\n"
              "    def test_ok(self):\n        self.assertTrue(True)\n\n\n"
              "if __name__ == '__main__':\n    unittest.main()\n")
CHAIN_RUN = "python3 -B vault/tools/tests/test_chain_fixture.py Chain"
CHAIN_BREAK = ("python3 -c \"import pathlib; p = pathlib.Path('vault/tools/tests/test_chain_fixture.py'); "
               "p.write_text(p.read_text().replace('assertTrue(True)', 'assertTrue(False)'))\" && " + CHAIN_RUN)


class ComposedChain(_G.RuntimeHarness):
    """AC9. The whole chain on a throwaway Studio, through the production CLIs.

    A real lock and bootstrap of a dev-spec whose run declares the verify-dev-spec
    step; terminal-verify BEFORE any receipt does not complete; tropo-verify, run
    as a non-author through its own CLI, writes the receipt; terminal-verify then
    completes, reading it. Then the same chain with the control removed: the tool
    will not say pass, so terminal-verify does not complete.

    Colliding state: a chain that skips a step can still end green. Each step's own
    output is asserted in order, and the production code is fingerprinted before
    and after (only journals may change).
    """

    STEP = "0b6b244c"

    def setUp(self):
        super().setUp()
        # The fixture pipeline gets the verify-dev-spec node as its one step.
        self.write(self.pipeline, type="pipeline", status="active", version="2.0.0",
                   children=[self.STEP])
        # A close step must declare exit criteria (bootstrap's v1.62 B2 refusal); this
        # one is evaluable in the fixture, so terminal revalidation can pass on its own.
        self.write(self.STEP, type="pipeline", subtype="workflow-node", status="active",
                   verification_class=True,
                   exit_criteria=["file:vault/tools/tests/test_chain_fixture.py.exists"])
        tests = self.root / "vault" / "tools" / "tests"
        tests.mkdir(parents=True, exist_ok=True)
        (tests / "test_chain_fixture.py").write_text(CHAIN_TEST)

    def spec_criterion(self, control):
        verify = {"method": "automated", "command": CHAIN_RUN,
                  "evidence": "run 2026-09-19 before the lock, green"}
        if control:
            verify["control"] = control
        self.patch_spec(author="argus-a186", capsule_version="1.13",
                        acceptance_criteria=[{"id": "AC1", "behavior": "the chain fixture passes",
                                              "verify": verify}])

    def production_fingerprint(self):
        h = hashlib.sha256()
        for p in sorted((self.root / "vault" / "tools").rglob("*.py")):
            h.update(str(p.relative_to(self.root)).encode()); h.update(p.read_bytes())
        return h.hexdigest()

    def tropo_verify(self, scratch):
        return subprocess.run([sys.executable, "-B", str(self.root / "vault/tools/tropo-verify.py"),
                               self.spec, "--as", "metis", "--root", str(self.root),
                               "--scratch", str(scratch)],
                              cwd=self.root, capture_output=True, text=True, env=self.clean_env)

    def run_chain(self, control):
        self.spec_criterion(control)
        activation, run = self.locked_run()
        head = self.commit_tree()
        before_code = self.production_fingerprint()
        early = self.runtime(activation, "terminal-verify", "--tested-sha", head)
        with tempfile.TemporaryDirectory(prefix="chain-scratch-") as scratch:
            verified = self.tropo_verify(scratch)
        receipts = [e for e in self.journal(run)
                    if e.get("event") == "verification_receipt" and e.get("step") == self.STEP]
        late = self.runtime(activation, "terminal-verify", "--tested-sha", head)
        return {"early": early, "verified": verified, "receipts": receipts, "late": late,
                "head": head, "code_changed": before_code != self.production_fingerprint()}

    @staticmethod
    def verdict(result):
        """terminal-verify exits 0 either way and states its verdict on its last line."""
        lines = (result.stdout or "").strip().splitlines()
        return lines[-1].strip() if lines else f"(no output; exit {result.returncode})"

    def test_the_chain_closes_on_the_non_authors_receipt(self):
        out = self.run_chain(control=CHAIN_BREAK)
        self.assertEqual(self.verdict(out["early"]), "incomplete_gaps",
                         "terminal-verify must not complete before any receipt exists")
        self.assertEqual(out["verified"].returncode, 0, out["verified"].stdout + out["verified"].stderr)
        self.assertIn("AC1    pass", out["verified"].stdout)
        self.assertIn("receipt: written: verdict pass", out["verified"].stdout)
        [receipt] = out["receipts"]
        self.assertEqual(receipt["data"]["verdict"], "pass")
        self.assertEqual(receipt["data"]["tested_commit_sha"], out["head"])
        self.assertEqual(self.verdict(out["late"]), "complete",
                         "terminal-verify must complete on the non-author's pass receipt")
        self.assertIn("dev_closed", [e.get("event") for e in self.journal(self.locked_identity()[2])])
        self.assertFalse(out["code_changed"], "the chain changed production code")

    def test_with_the_control_removed_the_tool_will_not_say_pass(self):
        out = self.run_chain(control=None)
        self.assertEqual(out["verified"].returncode, VERIFY.EXIT_NOT_PASS)
        self.assertIn("AC1    unverified", out["verified"].stdout)
        [receipt] = out["receipts"]
        self.assertNotEqual(receipt["data"]["verdict"], "pass")
        self.assertEqual(self.verdict(out["late"]), "incomplete_gaps",
                         "terminal-verify completed on a receipt that does not say pass")
        self.assertNotIn("dev_closed", [e.get("event") for e in self.journal(self.locked_identity()[2])])
        self.assertFalse(out["code_changed"])


if __name__ == "__main__":
    unittest.main()
