#!/usr/bin/env python3
"""f015aa6bdf1e — the mutation harness for the test package's telemetry redirect.
Copies the tools and tests into a throwaway Studio, empties the redirect in
tests/__init__.py there, and runs the direct test and ComposedChain under
`python3 -m unittest` with every GIT_* and TROPO_* variable scrubbed, so nothing but the
package can supply the redirect. The real tree is never edited.
    python3 -B tests/mutate_tests_package_redirect_f015aa6bdf1e.py --all
        the unmutated baseline must be green, then the mutation must turn each named test
        red BY ASSERTION; exit 0 only then. A red by error, a timeout or zero tests is never
        reported as caught.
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
ANCHOR = 'os.environ["TROPO_ORIGIN"] = "test"\n'
DIRECT = "tests.test_tests_package_redirect_f015aa6bdf1e.TheTestPackageRedirectsTelemetry"
CHAIN = "tests.test_tropo_verify.ComposedChain.test_the_chain_closes_on_the_non_authors_receipt"


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=900)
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
    with tempfile.TemporaryDirectory(prefix="mutate-f015aa6bdf1e-") as tmp:
        tools = _stage(Path(tmp))
        base = [_verdict(_run(tools, t)) for t in (DIRECT, CHAIN)]
        print("baseline (unmutated copy):", "GREEN" if base == [0, 0] else f"NOT GREEN {base}")
        if base != [0, 0]:
            return 2
        init = tools / "tests" / "__init__.py"
        original = init.read_text(encoding="utf-8")
        if original.count(ANCHOR) != 1:
            print(f"BROKEN MUTATION   redirect-removed: anchor appears {original.count(ANCHOR)} times")
            return 2
        # The regression a real hand makes: the package init emptied back to what it was.
        init.write_text("", encoding="utf-8")
        try:
            after = [_verdict(_run(tools, t)) for t in (DIRECT, CHAIN)]
        finally:
            init.write_text(original, encoding="utf-8")
        missed = 0
        for test, verdict in zip((DIRECT, CHAIN), after):
            caught = verdict == 1
            missed += not caught
            label = "RED (caught)" if caught else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR"
            print(f"{label:15} redirect-removed  ->  {test.rsplit('.', 1)[-1]}")
    print(f"mutations missed: {missed} of 2 tests")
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
