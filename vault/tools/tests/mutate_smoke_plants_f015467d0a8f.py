#!/usr/bin/env python3
"""mutate_smoke_plants_f015467d0a8f.py — the controls for task f015467d0a8f's verification.

  plant-back-in-real-tree (x3)  each plant check writes its plant into the REAL tree again (the
                                 defect); the kill test for that plant must go red.
  chokepoint-disabled           the validator's mint-id chokepoint never flags a call; the smoke
                                 test's adversarial half must go red (the gate's teeth survive the
                                 move into the throwaway Studio).

A control stages the COMMITTED tip in a throwaway detached worktree, so a mutated plant lands in
that worktree, never the shared tree. It applies ONE anchor-exact mutation (an anchor that does not
match exactly once is an error: a mutation that did not take proves nothing), runs one test with
python3 -B -m unittest inside the worktree's vault/tools, and restores the files with git before
the next control. Uncommitted edits are not tested; commit first.

  exit 0  MISSED  the test passed with its mechanism removed
  exit 1  CAUGHT  the test failed by assertion (failures, no errors)
  exit 2  ERROR   usage, an anchor that did not match once, a baseline that is not green, or an
                  error in the test run

--all runs every control, each test green unmutated first, and exits 0 only when every one is caught.

Usage (from vault/tools):
  python3 -B tests/mutate_smoke_plants_f015467d0a8f.py --mutation <name> --test <dotted test id>
  python3 -B tests/mutate_smoke_plants_f015467d0a8f.py --all
  python3 -B tests/mutate_smoke_plants_f015467d0a8f.py --list
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMOKE = "vault/tools/tests/test_capability_chain_smoke.py"
KILL = "tests.test_smoke_plants_throwaway_f015467d0a8f.KillLeavesNoPlant"
HALF = "tests.test_smoke_plants_throwaway_f015467d0a8f.AdversarialHalf"

#: (name, test id, why, edits). An edit is (Studio-relative file, anchor, replacement).
MUTATIONS = [
    (
        "two-homes-plant-in-real-tree",
        f"{KILL}.test_two_homes",
        "the two-homes check plants its tropo-mint-id.py duplicate in the real .tropo/scripts again",
        [(SMOKE, '    planted = studio / ".tropo" / "scripts" / "tropo-mint-id.py"',
          '    planted = TROPO_SCRIPTS / "tropo-mint-id.py"')],
    ),
    (
        "mint-plant-in-real-tree",
        f"{KILL}.test_mint_id",
        "the chokepoint check plants its bypass fixture in the real vault/tools again",
        [(SMOKE, '    fixture = studio / "vault" / "tools" / "_test_mint_id_bypass_fixture.py"',
          '    fixture = TOOLS / "_test_mint_id_bypass_fixture.py"')],
    ),
    (
        "coupling-plant-in-real-tree",
        f"{KILL}.test_coupling",
        "the coupling check plants feed0001 in the real vault/files again",
        [(SMOKE, '    files_dir = studio / "vault" / "files"', '    files_dir = VAULT / "files"')],
    ),
    (
        "chokepoint-disabled",
        f"{HALF}.test_mint_id",
        "the validator's mint-id chokepoint never flags a call",
        [("vault/tools/tropo-validate.py", "            if not (is_token_hex or is_uuid4_hexslice):",
          "            if True:")],
    ),
]


def git(args, cwd) -> str:
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


class Stage:
    def __init__(self):
        self.top = Path(git(["rev-parse", "--show-toplevel"], HERE))
        self.commit = git(["rev-parse", "HEAD"], self.top)
        self.base = Path(tempfile.mkdtemp(prefix="mutate-smoke-plants-"))
        self.wt = self.base / "wt"
        git(["worktree", "add", "--detach", str(self.wt), self.commit], self.top)

    def apply(self, name, edits):
        for rel, anchor, replacement in edits:
            path = self.wt / rel
            text = path.read_text(encoding="utf-8")
            n = text.count(anchor)
            if n != 1:
                raise RuntimeError(f"{name}: the anchor matched {n} times in {rel}, not once; the mutation did not take")
            path.write_text(text.replace(anchor, replacement, 1), encoding="utf-8")
        changed = sorted(filter(None, git(["diff", "--name-only"], self.wt).splitlines()))
        want = sorted({rel for rel, _a, _r in edits})
        if changed != want:
            raise RuntimeError(f"{name}: the worktree changed {changed or 'nothing'}, want {want}")

    def restore(self):
        git(["checkout", "--", "."], self.wt)
        # A mutated plant lands untracked in the worktree; clear exactly those three paths.
        for rel in (".tropo/scripts/tropo-mint-id.py", "vault/tools/_test_mint_id_bypass_fixture.py", "vault/files/feed0001.md"):
            p = self.wt / rel
            if p.exists() and not git(["ls-files", rel], self.wt):
                p.unlink()
        dirty = git(["status", "--porcelain", "--untracked-files=no"], self.wt)
        if dirty:
            raise RuntimeError(f"the worktree did not restore cleanly:\n{dirty}")

    def run(self, test_id):
        r = subprocess.run([sys.executable, "-B", "-m", "unittest", test_id], cwd=str(self.wt / "vault" / "tools"),
                           capture_output=True, text=True, timeout=1800)
        out = r.stdout + r.stderr
        ran = re.search(r"^Ran (\d+) tests?", out, re.M)
        if not ran or int(ran.group(1)) == 0:
            return "ERROR", f"no test ran for {test_id}: {out.strip()[-400:]}"
        if re.search(r"^OK\b", out, re.M):
            return "PASS", f"{ran.group(1)} test(s) OK"
        summary = re.search(r"^FAILED \(([^)]*)\)", out, re.M)
        if summary and "errors=" not in summary.group(1):
            first = re.search(r"^AssertionError: .*$", out, re.M)
            return "CAUGHT", f"{summary.group(1)}; {first.group(0)[:200] if first else ''}"
        return "ERROR", f"{summary.group(1) if summary else 'no summary'}: {out.strip()[-400:]}"

    def cleanup(self):
        try:
            git(["worktree", "remove", "--force", str(self.wt)], self.top)
        finally:
            shutil.rmtree(self.base, ignore_errors=True)


def control(stage, mutation, baseline):
    name, test_id, _why, edits = mutation
    if baseline:
        verdict, detail = stage.run(test_id)
        if verdict != "PASS":
            return "ERROR", f"baseline not green ({verdict}): {detail}"
    try:
        stage.apply(name, edits)
        verdict, detail = stage.run(test_id)
        return ("MISSED" if verdict == "PASS" else verdict), detail
    finally:
        stage.restore()


CODE = {"MISSED": 0, "CAUGHT": 1, "ERROR": 2}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mutation")
    ap.add_argument("--test")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        for name, test_id, why, _e in MUTATIONS:
            print(f"{name}  ({test_id})  {why}")
        return 0
    if not args.all and not (args.mutation and args.test):
        print("usage: --mutation <name> --test <id> | --all | --list", file=sys.stderr)
        return 2
    chosen = MUTATIONS if args.all else [m for m in MUTATIONS if m[0] == args.mutation]
    if not args.all and (len(chosen) != 1 or chosen[0][1] != args.test):
        print(f"unknown mutation {args.mutation} for {args.test}; --list shows the pairs", file=sys.stderr)
        return 2
    stage = Stage()
    print(f"[mutate-smoke-plants] commit {stage.commit[:12]} staged at {stage.wt}")
    try:
        verdicts = []
        for mutation in chosen:
            try:
                verdict, detail = control(stage, mutation, args.all)
            except Exception as exc:  # an anchor that did not take, a restore that failed
                verdict, detail = "ERROR", str(exc)
            print(f"[mutate-smoke-plants] {verdict:<6} {mutation[0]} -> {mutation[1]}: {detail.splitlines()[0][:220] if detail else ''}")
            if not args.all:
                return CODE[verdict]
            verdicts.append(verdict)
        if "ERROR" in verdicts:
            print(f"[mutate-smoke-plants] {len(verdicts)} controls: a control errored")
            return 2
        if "MISSED" in verdicts:
            print(f"[mutate-smoke-plants] {len(verdicts)} controls: a control was MISSED")
            return 1
        print(f"[mutate-smoke-plants] {len(verdicts)} controls: every control caught")
        return 0
    finally:
        stage.cleanup()


if __name__ == "__main__":
    sys.exit(main())
