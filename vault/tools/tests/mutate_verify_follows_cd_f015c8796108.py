#!/usr/bin/env python3
"""f015c8796108 — the mutation harness, shipped with the tests (the P1 and v1.102 slice shape).

Each mutation is a regression a real hand could make, and each removes one mechanism the
cure exists for. The harness copies the tools, capsules and tests into a throwaway Studio,
applies ONE named mutation there, runs its test and the pair that must stay green, and
restores. The real tree is never edited.

    python3 -B tests/mutate_verify_follows_cd_f015c8796108.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red
        BY ASSERTION and leave its pair green; exit 0 only then. A red by error, a timeout,
        zero tests, or an anchor that does not match exactly once is never reported as caught.

Run from vault/tools.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
T = "tests.test_verify_follows_cd_f015c8796108."

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "cd-ignored": (                        # the defect itself: the walk never moves its directory
        "tropo-verify.py",
        "                    cwd = moved\n",
        "                    pass\n",
        T + "TheHouseFormResolvesWhereItRuns.test_the_house_form_with_its_script_present_is_runnable",
        T + "TheRootRelativeFormStillResolvesAtTheRoot.test_a_missing_root_relative_script_is_still_blind"),
    "unfollowable-missing": (              # what the walk cannot follow is called missing again
        "tropo-verify.py",
        "                found.append((token, None, lost, i == 0))\n",
        "                found.append((token, cwd / token, None, i == 0))\n",
        T + "WhatTheWalkCannotFollowIsNeverCalledMissing.test_a_cd_to_a_variable",
        T + "TheHouseFormResolvesWhereItRuns.test_the_house_form_with_its_script_present_is_runnable"),
    "aim-scope-reads-the-root": (          # the second reader of the same fact drifts back
        "tropo-verify.py",
        '            return _is_wired_control(resolved.read_text(encoding="utf-8", errors="replace"))\n',
        '            return _is_wired_control((Path(worktree) / _token).read_text(encoding="utf-8", errors="replace"))\n',
        T + "TheAimScopeReadsTheSameResolver.test_a_house_form_wired_control_is_in_scope",
        T + "TheAimScopeReadsTheSameResolver.test_a_root_relative_wired_control_is_still_in_scope"),
    "pipe-carries-cwd": (                  # review 204: a cd joined by | or & moves the next command
        "tropo-verify.py",
        "            joined = next((sep for sep in (before, after) if sep not in _CD_JOINS), None)\n",
        "            joined = None\n",
        T + "ControlFlowThatDoesNotCarryACd.test_metis_pipeline_witness",
        T + "ControlFlowThatDoesNotCarryACd.test_a_pipe_after_the_script_is_not_a_cd_pipe"),
    "missing-dir-followed": (              # a cd that will fail is followed anyway
        "tropo-verify.py",
        "                elif not present:\n",
        "                elif False:\n",
        T + "ControlFlowThatDoesNotCarryACd.test_a_cd_to_a_directory_that_does_not_exist",
        T + "TheHouseFormResolvesWhereItRuns.test_the_house_form_with_its_script_present_is_runnable"),
    "conditional-cd-carries": (            # `A && cd x ; B` resolves B under x
        "tropo-verify.py",
        '            elif conditional and token in (";", "\\n", "||") and lost is None:\n',
        "            elif False:\n",
        T + "ControlFlowThatDoesNotCarryACd.test_a_cd_that_ran_only_after_an_earlier_success_stops_at_a_semicolon",
        T + "ControlFlowThatDoesNotCarryACd.test_a_conditional_cd_followed_only_by_and_is_still_followed"),
    "unreadable-dir-raises": (             # review 866: the cd probe's OSError escapes both callers
        "tropo-verify.py",
        "                except OSError as exc:       # e.g. an untraversable parent (Metis review 204)\n",
        "                except ValueError as exc:\n",
        T + "ADirectoryTheCheckCannotReadIsRefusedNotACrash.test_metis_witness_unreadable_half_is_refused_not_raised",
        T + "ADirectoryTheCheckCannotReadIsRefusedNotACrash.test_metis_witness_readable_half_follows_the_cd"),
    "unreadable-called-absent": (          # a present directory it cannot read is called absent
        "tropo-verify.py",
        "                    present, unreadable = False, type(exc).__name__\n",
        "                    present, unreadable = False, None\n",
        T + "ADirectoryTheCheckCannotReadIsRefusedNotACrash.test_metis_witness_unreadable_half_is_refused_not_raised",
        T + "ADirectoryTheCheckCannotReadIsRefusedNotACrash.test_metis_witness_readable_half_follows_the_cd"),
    "unreadable-script-raises": (          # the same class one probe later, at the script itself
        "tropo-verify.py",
        "            except OSError as exc:           # an untraversable parent: Metis review 204, again\n",
        "            except ValueError as exc:\n",
        T + "ADirectoryTheCheckCannotReadIsRefusedNotACrash.test_a_script_under_an_unreadable_cd_target_is_refused_not_raised",
        T + "ADirectoryTheCheckCannotReadIsRefusedNotACrash.test_a_script_under_an_unreadable_cd_target_readable_half"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: subprocess.CompletedProcess | None) -> int:
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f015c8796108-") as tmp:
        tools = _stage(Path(tmp))
        base = _verdict(_run(tools, T[:-1]))
        print("baseline (unmutated copy):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (rel, old, new, test, pair) in MUTATIONS.items():
            path = tools / rel
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print(f"BROKEN MUTATION   {name}: anchor appears {original.count(old)} times in {rel}")
                missed += 1
                continue
            path.write_text(original.replace(old, new), encoding="utf-8")
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                path.write_text(original, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.all:
        return every()
    parser.error("give --all")


if __name__ == "__main__":
    sys.exit(main())
