#!/usr/bin/env python3
"""f0159e057c18 — the controls for the release-plan fence tests: each puts back one way the lock tool could
again cut a record at a `---` quoted inside a scalar, and the case that names it must go red BY ASSERTION.

The harness stages the COMMITTED tip in a throwaway detached worktree (commit first: uncommitted edits are
not tested), applies ONE named mutation there by exact anchor, and runs ONE named test method plus its
pair. The real tree is never edited. The child environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_release_plan_fence_f0159e057c18.py --mutation NAME
        runs the method and its pair UNMUTATED first and exits 2 unless both are green; then:
        exit 1: the method failed BY ASSERTION and its pair stayed green (caught)
        exit 0: the method passed under the mutation (MISSED)
        exit 2: anything else: an error, zero tests, an anchor not matching exactly once
    python3 -B vault/tools/tests/mutate_release_plan_fence_f0159e057c18.py --all     exit 0 only if every one is caught
    python3 -B vault/tools/tests/mutate_release_plan_fence_f0159e057c18.py --list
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
MODULE = "tests.test_release_plan_fence_f0159e057c18"
SITES = MODULE + ".TheFourSitesReadOneRule."
SPLITTER = MODULE + ".TheSharedSplitter."
LOCK = "vault/tools/tropo-lock-release-plan.py"
GP = "vault/tools/lib/governed_path.py"

READ = SITES + "test_read_entry_reads_a_record_whole_past_a_quoted_fence"
WRITE = SITES + "test_the_surgical_plan_edit_changes_only_the_intended_lines"
RUN = SITES + "test_the_rendered_run_is_read_whole_before_its_binding_is_verified"
ENTRY = SITES + "test_the_rendered_entry_and_run_are_read_whole_before_their_projection_is_compared"

# name -> ([(file under the staged root, anchor, replacement)], the method that must go red, its pair)
MUTATIONS: dict = {
    "read-entry-raw-split": (        # Argus's named control: raw.split back at read_entry, a READ
        [(LOCK,
          "    split = governed_path.split_frontmatter(raw)\n    if split is None:\n        return None\n"
          "    try:\n        fm = _yaml_load(split.body) or {}\n",
          '    parts = raw.split("---", 2)\n    if len(parts) < 3:\n        return None\n'
          "    try:\n        fm = _yaml_load(parts[1]) or {}\n")],
        READ, WRITE),
    "patch-plan-raw-split": (        # raw.split back in the surgical plan edit, a WRITE
        [(LOCK,
          "    split = governed_path.split_frontmatter(raw)   # the one fence rule; a `---` inside a scalar is not a fence\n"
          '    if split is None:\n        raise LockRefused("release-plan has no parseable frontmatter block")\n'
          '    body_lines = split.body.strip("\\n").split("\\n")\n',
          '    parts = raw.split("---", 2)\n    if len(parts) < 3:\n        raise LockRefused("release-plan has no parseable frontmatter block")\n'
          '    body_lines = parts[1].strip("\\n").split("\\n")\n'),
         (LOCK, '    return "---\\n" + rendered + "\\n---" + split.rest\n',
          '    return "---\\n" + rendered + "\\n---" + parts[2]\n')],
        WRITE, READ),
    "run-binding-raw-split": (
        [(LOCK,
          "        split = governed_path.split_frontmatter(run_text)   # the one fence rule (f0159e057c18)\n"
          "        fm = _yaml_load(split.body) if split is not None else None\n",
          '        parts = run_text.split("---", 2)\n        fm = _yaml_load(parts[1]) if len(parts) >= 3 else None\n')],
        RUN, ENTRY),
    "entry-projection-raw-split": (
        [(LOCK,
          "            split = governed_path.split_frontmatter(text)   # the one fence rule (f0159e057c18)\n"
          "            fm = _yaml_load(split.body) if split is not None else None\n",
          '            parts = text.split("---", 2)\n            fm = _yaml_load(parts[1]) if len(parts) >= 3 else None\n')],
        ENTRY, RUN),
    "splitter-any-hyphens": (        # the shared rule weakened: any line CONTAINING three hyphens closes the block
        [(GP, '        if lines[index].rstrip("\\r") == "---":\n', '        if "---" in lines[index]:\n')],
        SPLITTER + "test_a_quoted_fence_inside_a_scalar_is_not_a_fence",
        SPLITTER + "test_an_unterminated_block_is_not_frontmatter"),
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
    tmp = Path(tempfile.mkdtemp(prefix="mutate-fence-"))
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
