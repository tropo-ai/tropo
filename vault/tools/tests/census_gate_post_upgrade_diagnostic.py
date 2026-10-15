#!/usr/bin/env python3
"""AC10 of dev-spec f0152d36c336 (post-upgrade self-diagnostic): readers move together. Talos T110,
builder D1 (phase 5).

UNRUN AT BUILD. Its author never ran the census on this Studio: builder rules forbid a census run,
and Talos T110 runs it. `--rehearse` runs the whole gate on a tiny two-commit FIXTURE repository (a
copy of tropo-run-suites.py, one changed lib file and seven stub suites named as the spec's
readers), so that the argument parsing, the census call, every assertion and the control hook have
run once. A rehearsal is NOT a verdict, and its output says so.

usage: python3 -B vault/tools/tests/census_gate_post_upgrade_diagnostic.py
           [--rehearse] [--control census-sees-red] [--timeout SECONDS]

The gate takes no argument: tip HEAD, parent HEAD^, run_census_f0154b0493ed.census on the tree it runs
in. Its own test methods assert:
  * each of test_release_guard_registry, test_box_self_test_three_outcomes,
    test_f1_step14a_candidate_reuse, test_tool_run_telemetry, test_compact_continue,
    test_compact_continue_harness_surfaces and test_post_upgrade_diagnostic is among the readers and
    has a row;
  * every row is green or RED at each end that ran, never EMPTY, TIMEOUT, NO-MATCH or
    RUNNER-OUTPUT-NOT-JSON (the runner's exit 0 also comes from a census that ran nothing);
  * every RED is identical by its whole failing set;
  * no row differs;
  * the vault index was in the census's snapshot of the generated state.

--control census-sees-red (also `acceptance_control_post_upgrade_diagnostic.py census-sees-red`):
an UNREFERENCED commit object is made (git hash-object, a temporary index, write-tree, commit-tree:
no ref moves, no working tree changes) whose tree is HEAD's with build_guards' (UNAVAILABLE, 3)
mapped to pass, while the new test stays; its parent is HEAD^, so the census sees the landing's
change plus the regression. The gate runs with it as tip, prints CONTROL APPLIED, and its no-differs
test must fail. Exit, as the controls driver's: 1 caught by assertion, 0 MISSED, 9 CONTROL REFUSED.
The commit object stays in the object store, unreferenced, until git's own garbage collection.

The census itself is SLOW (every reader suite at the tip, every non-green one at the parent too):
Talos runs it with `tropo-verify --with-index --timeout 10800`, from a Studio that holds the vault
index (the census snapshots the generated state from the repository it runs in).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
TREE = TOOLS.parents[1]

REQUIRED_READERS = ("test_release_guard_registry", "test_box_self_test_three_outcomes",
                    "test_f1_step14a_candidate_reuse", "test_tool_run_telemetry", "test_compact_continue",
                    "test_compact_continue_harness_surfaces", "test_post_upgrade_diagnostic")
UNPROVED = ("EMPTY", "TIMEOUT", "NO-MATCH", "RUNNER-OUTPUT-NOT-JSON")
MEASURED = ("green", "RED")
INDEX_REL = "vault/00-index.jsonl"
CONTROLS = ("census-sees-red",)
NOT_A_VERDICT = "REHEARSAL: a two-commit fixture repository, not this Studio. This is NOT a verdict on AC10."
CAUGHT, MISSED, REFUSED = 1, 0, 9
#: The real control's regression: the controls driver's gate-passes-unavailable case, in build_guards.
REAL_CONTROL_CASE = "gate-passes-unavailable"
#: The rehearsal's: the fixture lib's own stand-in for that mapping.
FIXTURE_TARGET = "vault/tools/lib/rehearsal_census_target.py"
FIXTURE_OLD = 'UNAVAILABLE_READS_AS = "could-not-run"'
FIXTURE_NEW = 'UNAVAILABLE_READS_AS = "pass"'


def _census_module():
    spec = importlib.util.spec_from_file_location("census_gate_run_census", TESTS / "run_census_f0154b0493ed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_env(extra=None) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    env.update(GIT_AUTHOR_NAME="census-gate", GIT_AUTHOR_EMAIL="census-gate@example.invalid",
               GIT_COMMITTER_NAME="census-gate", GIT_COMMITTER_EMAIL="census-gate@example.invalid")
    env.update(extra or {})
    return env


def git(repo, *args, stdin=None, extra_env=None, raw=False) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], input=stdin, capture_output=True,
                          encoding="utf-8", env=_git_env(extra_env))
    if done.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} exited {done.returncode}: {done.stderr.strip()[:300]}")
    return done.stdout if raw else done.stdout.strip()


class CensusGate(unittest.TestCase):
    """AC10's assertions over one census. main() sets the class attributes before the run."""

    REPO = TREE
    TIP = "HEAD"
    PARENT = "HEAD^"
    REQUIRED = REQUIRED_READERS
    TIMEOUT = 2400
    result = None

    @classmethod
    def setUpClass(cls):
        census = _census_module()
        cls.result = census.census(str(cls.REPO), cls.TIP, cls.PARENT, cls.TIMEOUT,
                                   log=lambda line: print(line, file=sys.stderr, flush=True))
        cls.rows = {row["suite"]: row for row in cls.result["suites"]}
        print(json.dumps({"census_summary": cls.result["summary"], "tip": cls.result["tip"],
                          "parent": cls.result["parent"], "ok": cls.result["ok"]}), file=sys.stderr)

    def test_each_required_suite_is_a_reader_with_a_row(self):
        missing = [suite for suite in self.REQUIRED if suite not in self.rows]
        self.assertEqual(missing, [], f"required readers without a census row: {missing}")

    def test_every_row_ran_green_or_red_at_each_end(self):
        unproved = [(row["suite"], end, row[end]["status"]) for row in self.result["suites"]
                    for end in ("tip", "parent") if row.get(end) is not None
                    and row[end]["status"] not in MEASURED]
        self.assertEqual(unproved, [], f"rows that did not run to green or RED: {unproved}")

    def test_every_red_is_identical_by_its_whole_failing_set(self):
        unequal = [row["suite"] for row in self.result["suites"]
                   if row["tip"]["status"] == "RED" and row["verdict"] != "identical"]
        self.assertEqual(unequal, [], f"RED at the tip and not identical to the parent: {unequal}")

    def test_no_row_differs(self):
        differs = [row["suite"] for row in self.result["suites"] if row["verdict"] == "differs"]
        self.assertEqual(differs, [], f"census rows that differ: {differs}")

    def test_the_vault_index_was_in_the_snapshot(self):
        present = (self.result.get("generated_state") or {}).get("present") or {}
        self.assertTrue(present.get(INDEX_REL), f"{INDEX_REL} was not in the census's snapshot: {present}")


def run_gate(repo, tip, parent, required, timeout) -> unittest.TestResult:
    CensusGate.REPO, CensusGate.TIP, CensusGate.PARENT = Path(repo), tip, parent
    CensusGate.REQUIRED, CensusGate.TIMEOUT = tuple(required), timeout
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(CensusGate)
    return unittest.TextTestRunner(verbosity=2, stream=sys.stderr).run(suite)


def build_fixture_repository(root: Path) -> Path:
    """--rehearse: two commits. The parent holds the runner, a lib file and seven stub suites named as
    the spec's readers, each naming the lib file; the tip changes the lib file. One stub (the
    diagnostic's) reads the mapping the control regresses. The ignored vault index exists, as in a
    Studio, so the census snapshot holds it."""
    repo = root / "fixture-repository"
    tests = repo / "vault" / "tools" / "tests"
    tests.mkdir(parents=True)
    shutil.copy2(TOOLS / "tropo-run-suites.py", repo / "vault" / "tools" / "tropo-run-suites.py")
    (repo / ".gitignore").write_text(INDEX_REL + "\n", encoding="utf-8")
    target = repo / FIXTURE_TARGET
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"VALUE = 1\n{FIXTURE_OLD}\n", encoding="utf-8")
    for suite in REQUIRED_READERS:
        check = ('self.assertEqual(rehearsal_census_target.UNAVAILABLE_READS_AS, "could-not-run")'
                 if suite == "test_post_upgrade_diagnostic" else
                 "self.assertIn(rehearsal_census_target.VALUE, (1, 2))")
        (tests / f"{suite}.py").write_text(
            "import sys, unittest\nfrom pathlib import Path\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'lib'))\n"
            "import rehearsal_census_target  # the changed file this stub reads\n\n\n"
            "class Stub(unittest.TestCase):\n    def test_it(self):\n        " + check + "\n\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n", encoding="utf-8")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fixture parent")
    target.write_text(f"VALUE = 2\n{FIXTURE_OLD}\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fixture tip: the landing's change")
    (repo / INDEX_REL).parent.mkdir(parents=True, exist_ok=True)
    (repo / INDEX_REL).write_text('{"fixture": "the generated vault index"}\n', encoding="utf-8")
    return repo


def make_control_commit(repo, path: str, old: str, new: str, scratch: Path) -> str:
    """An unreferenced commit: HEAD's tree with `old` replaced once by `new` in `path`, its parent
    HEAD^. Built through a temporary index; no ref moves and the working tree is untouched."""
    text = git(repo, "show", f"HEAD:{path}", raw=True)
    if text.count(old) != 1:
        raise ValueError(f"the anchor places {text.count(old)} times in HEAD:{path}")
    blob = git(repo, "hash-object", "-w", "--stdin", stdin=text.replace(old, new, 1))
    index = {"GIT_INDEX_FILE": str(scratch / "control-index")}
    git(repo, "read-tree", "HEAD", extra_env=index)
    mode = git(repo, "ls-tree", "HEAD", "--", path).split()[0]
    git(repo, "update-index", "--cacheinfo", f"{mode},{blob},{path}", extra_env=index)
    tree = git(repo, "write-tree", extra_env=index)
    return git(repo, "commit-tree", tree, "-p", "HEAD^", "-m",
               "census-sees-red control: an unreferenced commit (no ref names it)")


def run_control(repo, required, timeout, scratch: Path, rehearse: bool) -> int:
    if rehearse:
        path, old, new = FIXTURE_TARGET, FIXTURE_OLD, FIXTURE_NEW
    else:
        spec = importlib.util.spec_from_file_location(
            "census_gate_controls_driver", TESTS / "acceptance_control_post_upgrade_diagnostic.py")
        driver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(driver)
        case = driver.CASES[REAL_CONTROL_CASE]
        path, old, new = case["file"], case["old"], case["new"]
    try:
        commit = make_control_commit(repo, path, old, new, scratch)
    except (ValueError, RuntimeError) as exc:
        print(f"CONTROL REFUSED: census-sees-red: {exc}")
        return REFUSED
    parent = git(repo, "rev-parse", "HEAD^")
    print(f"CONTROL APPLIED: census-sees-red: unreferenced commit {commit[:12]} ({path}: "
          f"{old.strip()[:60]!r} -> {new.strip()[:60]!r}), parent {parent[:12]}")
    result = run_gate(repo, commit, parent, required, timeout)
    failed = {test.id().rsplit(".", 1)[-1] for test, _ in result.failures}
    if result.errors:
        print(f"CONTROL REFUSED: census-sees-red: red by error, not by assertion ({len(result.errors)})")
        return REFUSED
    if "test_no_row_differs" in failed:
        print(f"CAUGHT census-sees-red: test_no_row_differs failed ({sorted(failed)})")
        return CAUGHT
    print(f"MISSED census-sees-red: the no-differs test stayed green (failed: {sorted(failed)})")
    return MISSED


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AC10: the census gate for the post-upgrade diagnostic.")
    parser.add_argument("--rehearse", action="store_true",
                        help="a two-commit fixture repository: plumbing only, NOT a verdict")
    parser.add_argument("--control", choices=CONTROLS)
    parser.add_argument("--timeout", type=int, default=2400, help="seconds per suite (the census default)")
    args = parser.parse_args(argv)
    scratch = Path(tempfile.mkdtemp(prefix="census-gate-post-upgrade-diagnostic-")).resolve()
    try:
        if args.rehearse:
            print(NOT_A_VERDICT, file=sys.stderr)
            repo = build_fixture_repository(scratch)
        else:
            repo = TREE
        if args.control:
            code = run_control(repo, REQUIRED_READERS, args.timeout, scratch, args.rehearse)
        else:
            result = run_gate(repo, "HEAD", "HEAD^", REQUIRED_READERS, args.timeout)
            code = 0 if result.wasSuccessful() else 1
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if args.rehearse:
        print(NOT_A_VERDICT, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
