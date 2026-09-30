#!/usr/bin/env python3
"""f015b436dda1 — the mutation harness, shipped with the tests.

Each mutation removes one fix, or one of the rules that makes a fix safe (argus-a202's
conditions: a memo that shares its object must turn a test red; the policy candidates must never
be stale within one scan). The harness stages a throwaway Studio root (vault/tools with the whole
tests tree, the capsules, .tropo/scripts and a STUDIO.md), applies ONE named mutation there, and
runs ONE named test METHOD. The real tree is never edited. The child environment is stripped of
GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_pruning_scan_once_f015b436dda1.py --mutation NAME --test tests.MODULE.CLASS.METHOD
        runs the UNMUTATED method first and exits 2 unless it is green; then:
        exit 0: the method passed under the mutation (MISSED)
        exit 1: it failed BY ASSERTION (caught)
        exit 2: anything else: an error, a timeout, zero tests, an anchor not matching once
    python3 -B vault/tools/tests/mutate_pruning_scan_once_f015b436dda1.py --all
        for every mutation: its method and its pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.
    python3 -B vault/tools/tests/mutate_pruning_scan_once_f015b436dda1.py --list

A mutation is one or more edits; EVERY edit's anchor must match exactly once. It speaks
tropo-verify's control protocol: `CONTROL APPLIED:` once its edits are in, `CONTROL DID NOT
APPLY:` when an anchor misses, `CONTROL REFUSED:` when the unmutated method is not green, and it
prints the child runner's own `Ran N` and verdict lines so the count is the runner's.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]           # vault/tools
ROOT = TOOLS.parents[1]                                # the Studio
T = "tests.test_pruning_scan_once_f015b436dda1."
LIB = "lib/pruning_contract.py"
SCAN = T + "TheResultIsUnchanged.test_the_vault_scan_is_unchanged"
SCOPED = T + "TheResultIsUnchanged.test_the_scoped_check_is_unchanged"
SHARED = T + "TheMemoIsNeverShared.test_a_callers_edit_never_reaches_the_next_caller"
FAILURE = T + "TheMemoIsNeverShared.test_a_failure_is_never_remembered"
SWITCH = T + "ThePoliciesAreTheScansOwn.test_a_policy_switch_in_the_scans_records_reaches_every_carrier"
MEMO_MAX = "_STRICT_MEMO_MAX = 32768\n"

# name -> ([(file under vault/tools, anchor, replacement), ...], the method it must turn red, its pair)
MUTATIONS: dict = {
    # --- (A) the parse memo ---
    "memo-returns-shared": (        # a hit hands out the memo's own object
        [(LIB, "            return copy.deepcopy(cached)\n", "            return cached\n")],
        SHARED, FAILURE),
    "memo-stores-shared": (         # a miss keeps the object it hands to its caller
        [(LIB, "        kept = copy.deepcopy(parsed)\n", "        kept = parsed\n")],
        SHARED, FAILURE),
    "deep-store-unguarded": (       # the seam sweep's find: the store's copy raises on C4's plant
        [(LIB, "    try:\n        kept = copy.deepcopy(parsed)\n    except RecursionError:\n        return parsed\n",
          "    kept = copy.deepcopy(parsed)\n")],
        T + "TheMemoIsNeverShared.test_a_value_too_deep_to_copy_is_handed_out_as_parsed", SHARED),
    "deep-hit-unguarded": (         # a hit that cannot be copied raises instead of parsing again
        [(LIB, "        try:\n            return copy.deepcopy(cached)\n        except RecursionError:\n"
               "            pass\n",
          "        return copy.deepcopy(cached)\n")],
        T + "TheMemoIsNeverShared.test_a_hit_that_cannot_be_copied_parses_again", SHARED),
    "memo-ignores-loader": (        # a swapped loader answered from another loader's parse
        [(LIB, "    key = (_UniqueKeyLoader,\n", "    key = (None,\n")],
        T + "TheMemoIsNeverShared.test_a_swapped_loader_is_never_answered_from_another_loaders_parse",
        SHARED),
    "memo-key-collides": (          # the key stops naming the text
        [(LIB, '           hashlib.sha256(frontmatter_text.encode("utf-8", "surrogatepass")).hexdigest())\n',
          '           "one")\n')],
        T + "TheMemoIsNeverShared.test_two_texts_are_two_parses",
        T + "TheMemoIsNeverShared.test_the_memo_is_bounded"),
    "memo-unbounded": (             # the memo grows without bound
        [(LIB, "    if len(_STRICT_MEMO) >= _STRICT_MEMO_MAX:\n        _STRICT_MEMO.clear()\n", "")],
        T + "TheMemoIsNeverShared.test_the_memo_is_bounded", SHARED),
    "memo-bypassed": (              # every call parses again
        [(LIB, "    cached = _STRICT_MEMO.get(key)\n", "    cached = None\n")],
        T + "TheSavingIsReal.test_each_frontmatter_text_is_parsed_once", SCAN),
    # --- (C) the policy candidates ---
    "policies-per-carrier": (       # evaluate recomputes them whatever it is given
        [(LIB, "    policies = active_policy_candidates(current_records) if policies is None else list(policies)\n",
          "    policies = active_policy_candidates(current_records)\n")],
        T + "TheSavingIsReal.test_the_policy_candidates_are_computed_once_per_scan", SWITCH),
    "policies-cached-across-scans": (  # computed once per PROCESS, not per scan
        [(LIB, MEMO_MAX, MEMO_MAX + "_POLICY_MEMO: dict = {}\n"),
         (LIB, "    policies = active_policy_candidates(authority_records)\n",
          '    policies = _POLICY_MEMO.setdefault("scan", active_policy_candidates(authority_records))\n')],
        SWITCH, SCAN),
    "policies-from-the-index-on-disk": (  # stale while a batch holds newer rows
        [(LIB, "    policies = active_policy_candidates(authority_records)\n",
          "    policies = active_policy_candidates(load_target_index_union_strict(vault_root)[0])\n")],
        T + "APolicySwitchInsideOneBatch.test_the_carriers_row_equals_a_full_rebuilds", SCAN),
    "vault-scan-drops-policies": (
        [(LIB, "    policies = active_policy_candidates(authority_records)\n", "    policies = []\n")],
        SCAN, SCOPED),
    "scoped-check-drops-policies": (
        [(LIB, "                policies = active_policy_candidates(records)\n",
          "                policies = []\n")],
        SCOPED, SCAN),
    # --- (D) the directory symlink memo ---
    "symlink-memo-answers-false": (  # a symlinked root's carriers are scanned
        [(LIB, "                known = seen_dirs[candidate] = candidate.is_symlink()\n",
          "                known = seen_dirs[candidate] = False\n")],
        SCAN, SCOPED),
    "symlink-memo-bypassed": (      # the walk asks every component of every file
        [(LIB, "        if seen_dirs is not None and index < len(parts) - 1:\n", "        if False:\n")],
        T + "TheSavingIsReal.test_the_walk_asks_each_directory_once", SCAN),
    "symlink-memo-across-scans": (  # a directory's status outlives its scan
        [(LIB, MEMO_MAX, MEMO_MAX + "_SEEN_DIRS: dict = {}\n"),
         (LIB, "    seen_dirs: dict = {}\n    source_paths = [\n",
          "    seen_dirs: dict = _SEEN_DIRS\n    source_paths = [\n")],
        T + "TheSymlinkStatusIsTheScansOwn.test_a_root_that_becomes_a_symlink_is_seen_by_the_next_scan",
        SCAN),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(TOOLS.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # `lib` has no __init__.py and also spans .tropo/scripts/lib.
    shutil.copytree(ROOT / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done: subprocess.CompletedProcess | None) -> int:
    """0 passed, 1 failed BY ASSERTION, 2 anything else (an error, a timeout, zero tests)."""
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


def _runner_lines(done: subprocess.CompletedProcess | None) -> list:
    """The child runner's own count and verdict lines, for tropo-verify to read."""
    if done is None:
        return ["(the run timed out)"]
    return [line for line in done.stderr.splitlines()
            if line.startswith(("Ran ", "OK", "FAILED (", "AssertionError"))]


def _apply(tools: Path, name: str) -> tuple:
    """(originals {path: text}, error or None). Every edit's anchor must match exactly once."""
    originals: dict = {}
    for rel, old, new in MUTATIONS[name][0]:
        path = tools / rel
        text = path.read_text(encoding="utf-8")   # a second edit to one file reads the first's result
        originals.setdefault(path, text)          # the restore keeps the file as it was staged
        if text.count(old) != 1:
            _restore(originals)
            return {}, f"an anchor of {name!r} appears {text.count(old)} times in {rel}, not once"
        path.write_text(text.replace(old, new), encoding="utf-8")
    return originals, None


def _restore(originals: dict) -> None:
    for path, text in originals.items():
        path.write_text(text, encoding="utf-8")


def one(name: str, test: str) -> int:
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(MUTATIONS)}")
        return 2
    if test.count(".") < 3:
        print(f"CONTROL REFUSED: name one test METHOD (tests.MODULE.CLASS.METHOD), not {test!r}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f015b436dda1-") as tmp:
        tools = _stage(Path(tmp))
        baseline = _run(tools, test)
        if _verdict(baseline) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red under the "
                  f"mutation would prove nothing")
            print("\n".join(_runner_lines(baseline)))
            return 2
        _originals, broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        edits = MUTATIONS[name][0]
        print(f"CONTROL APPLIED: {name} ({len(edits)} edit(s) in "
              f"{', '.join(sorted({rel for rel, _o, _n in edits}))})")
        done = _run(tools, test)
        verdict = _verdict(done)
    print("\n".join(_runner_lines(done)))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed (MISSED)", "FAILED by assertion (caught)",
                                                     "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f015b436dda1-") as tmp:
        tools = _stage(Path(tmp))
        for name, (edits, test, pair) in MUTATIONS.items():
            baselines = {method: _verdict(_run(tools, method)) for method in (test, pair) if method}
            if any(verdict != 0 for verdict in baselines.values()):
                print(f"UNMUTATED NOT GREEN  {name}: {baselines}; a red would prove nothing")
                missed += 1
                continue
            originals, broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair)) if pair else 0
            finally:
                _restore(originals)
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}"
                  + (f"  (pair {pair.rsplit('.', 1)[-1]})" if pair else ""))
            if verdict == 2 and done is not None:
                print(done.stderr[-1500:])
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    args = parser.parse_args()
    if args.list:
        for name, (edits, test, pair) in MUTATIONS.items():
            print(f"{name:34} {test.rsplit('.', 2)[-2]}.{test.rsplit('.', 1)[-1]}")
        return 0
    if args.all:
        return every()
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, --list, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
