#!/usr/bin/env python3
"""f015e11d3817: the mutation harness, shipped with the tests (the P1 harness's shape).

Each mutation is a regression a real hand could make, and each removes the one mechanism it names.
The harness copies the tools, capsules and tests into a throwaway Studio, applies ONE mutation there,
runs its test and the pair that must stay green, and restores. The real tree is never edited.

    python3 -B tests/mutate_refresh_pruning_scope_f015e11d3817.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red BY
        ASSERTION and leave its pair green; exit 0 only then. A red by error, a timeout, zero tests
        run, or an anchor that does not match exactly once is never reported as caught.
    python3 -B tests/mutate_refresh_pruning_scope_f015e11d3817.py --list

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
T = "tests.test_refresh_pruning_scope_f015e11d3817."

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "vault-wide-again": (                  # the Gardener ignores the scope and scans every file
        "lib/gardener.py",
        "                if pruning_uids is None\n",
        "                if True\n",
        T + "ReadsOnlyItsOwnFile.test_an_only_refresh_reads_no_other_source_file_for_pruning",
        T + "ScopedRowEqualsFullRow.test_an_override_bearing_record"),
    "refresh-drops-its-scope": (           # the --only refresh stops passing its UID
        "tropo-rebuild-index.py",
        "        pruning_scope={uid} if uid else None,\n",
        "        pruning_scope=None,\n",
        T + "ReadsOnlyItsOwnFile.test_an_only_refresh_reads_no_other_source_file_for_pruning",
        T + "ScopedRowEqualsFullRow.test_a_pruning_carrier_with_a_closure_candidate"),
    "scoped-check-returns-nothing": (       # the scoped evaluation loses the record's own result
        "lib/pruning_contract.py",
        "            results.append(_indexed_row_check(\n"
        "                uid, row, vault_root, records, expected_path=expected_path, policies=policies))\n",
        "            pass\n",
        T + "ScopedRowEqualsFullRow.test_a_pruning_carrier_with_a_closure_candidate",
        T + "ReadsOnlyItsOwnFile.test_an_only_refresh_reads_no_other_source_file_for_pruning"),
    # argus-a202's gate (evt 1721): the next two survived every suite before the no-block test.
    "carriers-only-scope": (               # only a record that carries a block gets the scope
        "tropo-rebuild-index.py",
        "        pruning_scope={uid} if uid else None,\n",
        '        pruning_scope={uid} if "pruning" in rec else None,\n',
        T + "ANoBlockRecordReadsOnlyItsOwnFile.test_a_record_with_no_pruning_block_reads_only_its_own_file",
        T + "ReadsOnlyItsOwnFile.test_an_only_refresh_reads_no_other_source_file_for_pruning"),
    "duplicate-claim-walk": (              # the scoped check walks the vault for other claims
        "lib/pruning_contract.py",
        "    for uid in sorted(set(uids)):\n",
        "    claims: dict[str, list[Path]] = {}\n"
        "    for path in iter_eligible_markdown(vault_root):\n"
        "        claims.setdefault(_source_uid(path), []).append(path)\n"
        "    for uid in sorted(set(uids)):\n",
        T + "ANoBlockRecordReadsOnlyItsOwnFile.test_a_record_with_no_pruning_block_reads_only_its_own_file",
        T + "ScopedRowEqualsFullRow.test_a_pruning_carrier_with_a_closure_candidate"),
    "eligibility-parity-broken": (         # the walker gains a root the single-file check lacks
        "lib/pruning_contract.py",
        '        (vault_root / "vault" / "capsules", False),\n',
        '        (vault_root / "vault" / "capsules", True),\n',
        T + "EligibilityParity.test_the_single_file_check_agrees_with_the_walker",
        T + "ANoBlockRecordReadsOnlyItsOwnFile.test_a_record_with_no_pruning_block_reads_only_its_own_file"),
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
    with tempfile.TemporaryDirectory(prefix="mutate-f015e11d3817-") as tmp:
        tools = _stage(Path(tmp))
        done = _run(tools, T[:-1])
        base = _verdict(done)
        print("baseline (unmutated copy):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            for line in (done.stderr if done else "").splitlines():
                if line.startswith(("FAIL: ", "ERROR: ")):
                    print(f"  {line}")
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
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, (_rel, _old, _new, test, pair) in MUTATIONS.items():
            print(f"{name:32} {test.rsplit('.', 2)[-2]}  (pair: {pair.rsplit('.', 2)[-2]})")
        return 0
    if args.all:
        return every()
    parser.error("give --all or --list")


if __name__ == "__main__":
    sys.exit(main())
