#!/usr/bin/env python3
"""f015ab311beb — the controls for the harness-name tests: each puts back one way a misspelled harness
could again read as an unobservable one, and the test that names it must go red BY ASSERTION.

The harness stages the COMMITTED tip in a throwaway detached worktree (commit first: uncommitted edits
are not tested), applies ONE named mutation there by exact anchor, and runs ONE named test method plus
its pair. The real tree is never edited. The child environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_boot_read_harness_f015ab311beb.py --mutation NAME
        runs the method and its pair UNMUTATED first and exits 2 unless both are green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION and its pair stayed green (caught)
        exit 2: anything else: an error, zero tests, an anchor not matching exactly once
    python3 -B vault/tools/tests/mutate_boot_read_harness_f015ab311beb.py --all      exit 0 only if every one is caught
    python3 -B vault/tools/tests/mutate_boot_read_harness_f015ab311beb.py --list
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]      # vault/tools
ROOT = TOOLS.parents[1]                          # the Studio
T = "tests.test_boot_read_report.HarnessNames."
LIB = "vault/tools/lib/boot_reads.py"
POINTER = ".tropo/playbooks/agent-activation.playbook.md"
CALL = "harness = resolve_harness(args.harness or os.environ.get('TROPO_BOOT_READ_HARNESS'))"

# name -> ([(file under the staged root, anchor, replacement)], the method that must go red, its pair that must not)
MUTATIONS: dict = {
    "single-test-restored": (        # the old `!= 'claude'` test alone: claude-code and every typo read as unobservable
        [(LIB, CALL, "harness = args.harness or os.environ.get('TROPO_BOOT_READ_HARNESS')")],
        T + "test_claude_code_is_the_same_harness_as_claude",
        T + "test_real_harnesses_that_cannot_be_observed_keep_the_diagnostic"),
    "alias-dropped": (               # claude-code becomes a typo
        [(LIB, "HARNESS_ALIASES = {'claude-code': 'claude'}", "HARNESS_ALIASES = {}")],
        T + "test_claude_code_is_the_same_harness_as_claude",
        T + "test_a_value_that_is_not_a_harness_names_itself_and_exits_two"),
    "typo-exits-zero": (             # the misuse is named but the exit says all is well
        [(LIB, "        print(str(exc), file=sys.stderr)\n        return 2\n",
          "        print(str(exc), file=sys.stderr)\n        return 0\n")],
        T + "test_a_value_that_is_not_a_harness_names_itself_and_exits_two",
        T + "test_claude_code_is_the_same_harness_as_claude"),
    "typo-called-unobservable": (     # the two states collapse back into one exception type
        [(LIB, "raise UnknownHarness('unknown harness", "raise ValueError('unknown harness")],
        T + "test_a_value_that_is_not_a_harness_names_itself_and_exits_two",
        T + "test_claude_code_is_the_same_harness_as_claude"),
    "pointer-values-dropped": (       # the instruction is read before the tool: without the values the agent repeats the miss
        [(POINTER, " (`claude` for Claude Code; `codex`, `gemini`, or `unknown`)", "")],
        T + "test_the_accepted_values_are_pinned_and_the_kernel_pointer_names_them",
        T + "test_claude_code_is_the_same_harness_as_claude"),
}


def child_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))} | {"PYTHONDONTWRITEBYTECODE": "1"}


def run_method(staged: Path, method: str):
    p = subprocess.run([sys.executable, "-B", "-m", "unittest", method], cwd=staged / "vault/tools",
                       capture_output=True, text=True, env=child_env(), timeout=300)
    out = p.stdout + p.stderr
    ran = re.search(r"Ran (\d+) test", out)
    verdict = "passed" if p.returncode == 0 else ("assertion" if re.search(r"FAILED \(failures=\d+\)", out) else "error")
    return verdict, int(ran.group(1)) if ran else 0, out


def stage() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="mutate-harness-names-"))
    subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "-q", "--detach", str(tmp / "wt"), "HEAD"],
                   check=True, env=child_env())
    return tmp


def unstage(tmp: Path):
    subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tmp / "wt")],
                   capture_output=True, env=child_env())
    shutil.rmtree(tmp, ignore_errors=True)


def one(name: str) -> int:
    edits, method, pair = MUTATIONS[name]
    tmp = stage()
    try:
        wt = tmp / "wt"
        for m in (method, pair):
            verdict, ran, out = run_method(wt, m)
            if verdict != "passed" or ran != 1:
                print(f"CONTROL REFUSED: {m} is not green unmutated ({verdict}, ran {ran})\n{out[-600:]}")
                return 2
        for rel, anchor, replacement in edits:
            path = wt / rel
            text = path.read_text()
            if text.count(anchor) != 1:
                print(f"CONTROL DID NOT APPLY: {name}: anchor found {text.count(anchor)} times in {rel}")
                return 2
            path.write_text(text.replace(anchor, replacement))
        print(f"CONTROL APPLIED: {name}")
        verdict, ran, out = run_method(wt, method)
        pair_verdict, pair_ran, _ = run_method(wt, pair)
        if ran != 1 or pair_ran != 1:
            print(f"ERROR {name}: ran {ran}/{pair_ran} tests")
            return 2
        if verdict == "passed":
            print(f"MISSED {name}: {method} stayed green with the mechanism removed")
            return 0
        if verdict != "assertion":
            print(f"ERROR {name}: {method} failed by exception, not assertion\n{out[-600:]}")
            return 2
        if pair_verdict != "passed":
            print(f"ERROR {name}: the pair {pair} went {pair_verdict} too: the mutation broke more than its mechanism")
            return 2
        first = next((l for l in out.splitlines() if l.startswith("AssertionError")), "AssertionError")
        print(f"CAUGHT {name} -> {method.rsplit('.', 1)[1]} (pair green): {first[:160]}")
        return 1
    finally:
        unstage(tmp)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--mutation", choices=sorted(MUTATIONS))
    g.add_argument("--all", action="store_true")
    g.add_argument("--list", action="store_true")
    a = p.parse_args()
    if a.list:
        print("\n".join(sorted(MUTATIONS)))
        return 0
    if a.mutation:
        return one(a.mutation)
    codes = {n: one(n) for n in sorted(MUTATIONS)}
    bad = [n for n, c in codes.items() if c != 1]
    print(f"{len(codes)} controls: " + ("every control caught" if not bad else "NOT caught: " + ", ".join(bad)))
    return 0 if not bad else 2


if __name__ == "__main__":
    sys.exit(main())
