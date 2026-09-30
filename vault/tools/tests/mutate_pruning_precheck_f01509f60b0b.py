#!/usr/bin/env python3
"""f01509f60b0b — the mutation harness, shipped with the tests.

Each mutation removes one mechanism of the pre-check in lib/pruning_contract.py. The harness
copies the tools, capsules and tests into a throwaway Studio, applies ONE named mutation there,
runs its test and the pair that must stay green, and restores. The real tree is never edited.

    python3 -B tests/mutate_pruning_precheck_f01509f60b0b.py --all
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
T = "tests.test_pruning_precheck_f01509f60b0b."
#: The pre-check's line exactly as it stands in the source, whose `b"\\"` is two backslashes.
GUARD = '    if b"pruning" not in frontmatter_bytes and b"\\\\" not in frontmatter_bytes:\n'

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "precheck-removed": (                  # every record parsed again: the 42 s gesture
        "lib/pruning_contract.py",
        GUARD + "        return False\n",
        "",
        T + "TheParseIsSkippedWhereItCannotMatter"
            ".test_front_matter_without_the_word_or_a_backslash_is_answered_without_parsing",
        T + "TheAnswerIsUnchanged.test_a_plain_top_level_key_is_found"),
    "backslash-guard-dropped": (           # an escaped key answered False without a parse
        "lib/pruning_contract.py",
        GUARD,
        '    if b"pruning" not in frontmatter_bytes:\n',
        T + "TheAnswerIsUnchanged.test_a_yaml_escaped_key_is_still_found",
        T + "TheParseIsSkippedWhereItCannotMatter"
            ".test_front_matter_without_the_word_or_a_backslash_is_answered_without_parsing"),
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
    with tempfile.TemporaryDirectory(prefix="mutate-f01509f60b0b-") as tmp:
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
