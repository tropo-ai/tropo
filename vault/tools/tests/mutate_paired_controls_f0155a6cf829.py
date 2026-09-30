#!/usr/bin/env python3
"""f0155a6cf829 — the mutation harness, shipped with the tests (the P1 and v1.102 slice shape).

Each mutation removes one mechanism the cure exists for, in one of its three homes: the
shared resolver (lib/criterion_controls.py), tropo-verify, or tropo-evidence-bridge. The
harness copies the tools, capsules and tests into a throwaway Studio, applies ONE named
mutation there, runs its test and the pair that must stay green, and restores. The real
tree is never edited.

    python3 -B tests/mutate_paired_controls_f0155a6cf829.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red
        BY ASSERTION and leave its pair green; exit 0 only then. A red by error, a timeout,
        zero tests, a skip, or an anchor that does not match exactly once is never caught.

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
T = "tests.test_paired_controls_f0155a6cf829."
DECIDES = T + "TheTestSpecControlDecides."
EVERY = T + "EveryMatchedControlIsJudged."
UNREAD = T + "AnUnreadableSourceIsNeverNoControls."
BRIDGE = T + "TheBridgeReadsTheSameResolver."
HONEST = "tests.test_release_receipts_honest_columns_f015d1df023a."

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "test-spec-lookup-removed": (          # the task's own control: the paired record unread
        "lib/criterion_controls.py",
        "    for uid in _paired_uids(dev_spec):\n",
        "    for uid in []:\n",
        DECIDES + "test_a_criterion_with_only_a_test_spec_control_passes_when_it_fails_as_expected",
        DECIDES + "test_the_criterions_own_control_takes_precedence"),
    "only-first-control-judged": (         # one matched control sampled, the rest ignored
        "tropo-verify.py",
        "        for n, ctl in enumerate(controls.controls):\n",
        "        for n, ctl in enumerate(controls.controls[:1]):\n",
        EVERY + "test_one_blind_control_of_two_keeps_the_criterion_from_passing",
        DECIDES + "test_a_criterion_with_only_a_test_spec_control_passes_when_it_fails_as_expected"),
    "unresolved-reads-no-controls": (      # the quiet waiver, in the verifier
        "tropo-verify.py",
        "        if controls.unresolved:\n",
        "        if False:\n",
        UNREAD + "test_a_paired_record_absent_at_the_tested_commit_reads_blind",
        DECIDES + "test_a_criterion_with_only_a_test_spec_control_passes_when_it_fails_as_expected"),
    "own-control-precedence-lost": (       # a criterion's own control overridden by the pairing
        "lib/criterion_controls.py",
        "    if own:\n",
        "    if False:\n",
        DECIDES + "test_the_criterions_own_control_takes_precedence",
        DECIDES + "test_a_criterion_with_only_a_test_spec_control_passes_when_it_fails_as_expected"),
    "bridge-reads-dev-spec-only": (        # the second reader drifts back to one home
        "tropo-evidence-bridge.py",
        '                    "controlled": bool(found.controls),\n',
        '                    "controlled": bool(v.get("control")),\n',
        BRIDGE + "test_the_bridge_counts_a_test_spec_control_as_a_control",
        BRIDGE + "test_an_unreadable_source_blocks_even_beside_a_controlled_pass"),
    "bridge-ignores-unresolved": (         # the quiet waiver, in the bridge
        "tropo-evidence-bridge.py",
        '        if c.get("unresolved"):\n',
        "        if False:\n",
        BRIDGE + "test_an_unreadable_source_blocks_even_beside_a_controlled_pass",
        BRIDGE + "test_the_bridge_counts_a_test_spec_control_as_a_control"),
    # f015d1df023a, which rides with this build (argus-a200 1640): the release-status report.
    "blind-back-under-green": (            # the record's own control
        "tropo-release-receipts.py",
        "        elif verdict in NOT_MEASURED:\n",
        '        elif verdict == "blind":\n            counts["unverified"] += 1\n'
        "        elif verdict in NOT_MEASURED:\n",
        HONEST + "EveryVerdictLandsInItsHonestColumn.test_blind_is_its_own_column_never_green",
        HONEST + "EveryVerdictLandsInItsHonestColumn.test_nothing_measured_is_never_could_not_read"),
    "unknown-verdict-dropped": (           # an unknown word falls silently out of the table
        "tropo-release-receipts.py",
        '            counts["unknown"] += 1\n',
        "            seen -= 1\n",
        HONEST + "AnUnknownVerdictIsVisible.test_an_unknown_word_is_counted_and_named_never_not_yet_run",
        HONEST + "EveryVerdictLandsInItsHonestColumn.test_blind_is_its_own_column_never_green"),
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
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests, a skip)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 2 if any("skipped=" in line for line in lines if line.startswith("OK")) else 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0155a6cf829-") as tmp:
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
