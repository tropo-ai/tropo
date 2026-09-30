#!/usr/bin/env python3
"""The controls for the identifier-field tests: each puts back one way the set could again drift or over-reach,
and the case that names it must go red BY ASSERTION with its pair still green.

The harness stages the COMMITTED tip in a throwaway detached worktree (commit first: uncommitted edits are not
tested), applies ONE named mutation there by exact anchor, and runs ONE named test method plus its pair. The real
tree is never edited. The child environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_identifier_fields_one_set.py --mutation NAME
        runs the method and its pair UNMUTATED first and exits 2 unless both are green; then:
        exit 1: the method failed BY ASSERTION and its pair stayed green (caught)
        exit 0: the method passed under the mutation (MISSED)
        exit 2: anything else: an error, zero tests, an anchor not matching exactly once
    python3 -B vault/tools/tests/mutate_identifier_fields_one_set.py --all      exit 0 only if every one is caught
    python3 -B vault/tools/tests/mutate_identifier_fields_one_set.py --list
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
MODULE = "tests.test_identifier_fields_one_set"
SET = "vault/tools/lib/identifier_fields.py"
VALIDATE = "vault/tools/tropo-validate.py"
BUILD = "vault/tools/tropo-build-release.py"
GP = "vault/tools/lib/governed_path.py"

V_SKIP = MODULE + ".TheValidatorWalker.test_every_identifier_field_is_skipped_at_the_top_level_and_nested"
V_DANGLING = MODULE + ".TheValidatorWalker.test_a_dangling_reference_in_an_ordinary_field_is_still_flagged"
B_SKIP = MODULE + ".TheBuilderWalker.test_every_identifier_field_is_skipped_at_the_top_level_and_nested"
B_DANGLING = MODULE + ".TheBuilderWalker.test_a_dangling_reference_in_an_ordinary_field_is_still_collected"
CENSUS = MODULE + ".TheCensus.test_no_second_copy_of_the_set_exists"
CONTENTS = MODULE + ".TheSharedSet.test_it_names_exactly_the_three_identifier_fields"

SET_LINE = 'IDENTIFIER_FIELDS = frozenset({"tropo_agent_id", "registry_uid", "close_change_id"})'
SET_WITHOUT = 'IDENTIFIER_FIELDS = frozenset({"tropo_agent_id", "registry_uid"})'
V_ANCHOR = "                if key_str in IDENTIFIER_FIELDS:\n                    continue\n"
B_ANCHOR = "            if key_str in IDENTIFIER_FIELDS:\n                continue\n"

# name -> ([(file under the staged root, anchor, replacement)], the method that must go red, its pair)
MUTATIONS: dict = {
    # Argus's control 3: close_change_id removed from the shared set turns the closed tasks red again, at each reader.
    "set-drops-close-change-id-at-the-validator": ([(SET, SET_LINE, SET_WITHOUT)], V_SKIP, V_DANGLING),
    "set-drops-close-change-id-at-the-builder": ([(SET, SET_LINE, SET_WITHOUT)], B_SKIP, B_DANGLING),
    # The regression a real hand makes: a local frozenset back in one reader, "just for this walker".
    "validator-local-copy-restored": (
        [(VALIDATE, V_ANCHOR,
          "                if key_str in frozenset({'tropo_agent_id', 'registry_uid'}):\n                    continue\n")],
        V_SKIP, B_SKIP),
    "builder-local-copy-restored": (
        [(BUILD, B_ANCHOR,
          "            if key_str in frozenset({'tropo_agent_id', 'registry_uid'}):\n                continue\n")],
        B_SKIP, V_SKIP),
    # Over-reach: a real relationship field silenced. Argus's control 2, at each reader.
    "validator-also-skips-refs": (
        [(VALIDATE, V_ANCHOR,
          "                if key_str in IDENTIFIER_FIELDS or key_str == 'refs':\n                    continue\n")],
        V_DANGLING, V_SKIP),
    "builder-also-skips-refs": (
        [(BUILD, B_ANCHOR,
          "            if key_str in IDENTIFIER_FIELDS or key_str == 'refs':\n                continue\n")],
        B_DANGLING, B_SKIP),
    # Argus's control 4: a second copy planted in an ordinary tool must turn the census red.
    "second-copy-planted": (
        [(GP, "FRONTMATTER_CEILING = 1 << 20\n",
          "FRONTMATTER_CEILING = 1 << 20\n_SKIP_THESE = frozenset({'tropo_agent_id', 'registry_uid'})\n")],
        CENSUS, CONTENTS),
}


def child_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))} | {"PYTHONDONTWRITEBYTECODE": "1"}


def run_method(staged: Path, method: str):
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", method], cwd=staged / "vault/tools",
                          capture_output=True, text=True, env=child_env(), timeout=300)
    out = proc.stdout + proc.stderr
    ran = re.search(r"Ran (\d+) test", out)
    verdict = "passed" if proc.returncode == 0 else ("assertion" if re.search(r"FAILED \(failures=\d+\)", out) else "error")
    return verdict, int(ran.group(1)) if ran else 0, out


def stage() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="mutate-identifier-fields-"))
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
            text = path.read_text(encoding="utf-8")
            if text.count(anchor) != 1:
                print(f"CONTROL DID NOT APPLY: {name}: anchor found {text.count(anchor)} times in {rel}")
                return 2
            path.write_text(text.replace(anchor, replacement), encoding="utf-8")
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
        print(f"CAUGHT {name} -> {method.rsplit('.', 1)[1]} (pair green): {first[:170]}")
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
