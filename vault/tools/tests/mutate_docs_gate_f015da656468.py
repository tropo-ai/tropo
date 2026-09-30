#!/usr/bin/env python3
"""mutate_docs_gate_f015da656468.py — the docs site's Python controls (dev-spec f015da656468,
test-spec f01578028a3f): each removes the mechanism a test names and shows the test goes red.

A control stages the COMMITTED tip in a throwaway detached worktree (git worktree add --detach). That
root carries everything AC8, AC9 and AC12 read (Contract 13): the Studio Map and its render, the boot
derivations and their sources, the validator, tropo-compact-continue.py and the compaction page,
because it is the whole committed tree and the tests take ROOT from their own location. The control
applies ONE anchor-exact mutation there (an anchor that does not match exactly once is an error: a
mutation that did not take proves nothing), runs one test with python3 -B -m unittest inside that
root's vault/tools, and restores the file with git before the next control. Uncommitted edits are not
tested; commit first.

  exit 0  MISSED  the test passed with its mechanism removed
  exit 1  CAUGHT  the test failed by assertion (failures, no errors)
  exit 2  ERROR   usage, an anchor that did not match once, a baseline that is not green, or an
                  error in the test run

--all runs every control, each test green unmutated first, and exits 0 only when every one is caught.

Usage (from vault/tools):
  python3 -B tests/mutate_docs_gate_f015da656468.py --mutation <name> --test <dotted test id>
  python3 -B tests/mutate_docs_gate_f015da656468.py --all
  python3 -B tests/mutate_docs_gate_f015da656468.py --list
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
PAGE = "vault/files/my-ai-session-was-compacted-f015c99b27b1.md"
SHIP_TEST = "tests.test_docs_site_ship_f015da656468"

#: (name, test id, why, edits). An edit is (Studio-relative file, anchor, replacement); an anchor of
#: None appends the replacement to the file.
MUTATIONS = [
    (
        "sanitiser-check-skipped",
        f"{SHIP_TEST}.BoxBodyUnchanged",
        "the comparison of Step 10's output with its input is skipped, so the argo-dogfood fixture passes as unchanged",
        [("vault/tools/tests/test_docs_site_ship_f015da656468.py", "        if (box / rel).read_bytes() != before:", "        if False:")],
    ),
    (
        "map-body-edited",
        f"{SHIP_TEST}.HandbookRetired.test_map_fresh_and_boot_derivations_fresh",
        "the Studio Map body changes after its render and the boot derivations were made; both must read stale",
        [("docs/tropo-studio-map.md", None, "\nA line the render never saw.\n")],
    ),
    (
        "gate-skips-docs",
        "tests.test_publish_gate_docs_f015da656468.StaleSnapshotRefused",
        "the publish gate no longer runs the docs freshness rule",
        [(
            "vault/tools/tropo-publish-scope-gate.py",
            "    docs_violations, docs_checked = docs_freshness(root, source_commit, manifest.prefix)",
            "    docs_violations, docs_checked = [], None",
        )],
    ),
    (
        "coverage-not-bound",
        "tests.test_publish_gate_docs_f015da656468",
        "the gate iterates the manifest's recorded pages only, as before, without binding them to the navigation",
        [(
            "vault/tools/tropo-publish-scope-gate.py",
            "    violations.extend(docs_coverage(pages, nav_path, nav_keys, manifest_path, commit))",
            "    violations.extend([])",
        )],
    ),
    (
        "trigger-reworded-on-page",
        f"{SHIP_TEST}.CompactionTrigger.test_page_carries_trigger_line",
        "one word of the trigger line is reworded on the compaction page",
        [(PAGE, "do not activate and never run", "do not activate and do not run")],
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
        self.base = Path(tempfile.mkdtemp(prefix="mutate-docs-gate-"))
        self.wt = self.base / "wt"
        git(["worktree", "add", "--detach", str(self.wt), self.commit], self.top)

    def apply(self, name, edits):
        for rel, anchor, replacement in edits:
            path = self.wt / rel
            text = path.read_text(encoding="utf-8")
            if anchor is None:
                path.write_text(text + replacement, encoding="utf-8")
                continue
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
        dirty = git(["status", "--porcelain", "--untracked-files=no"], self.wt)
        if dirty:
            raise RuntimeError(f"the worktree did not restore cleanly:\n{dirty}")

    def run(self, test_id):
        r = subprocess.run([sys.executable, "-B", "-m", "unittest", test_id], cwd=str(self.wt / "vault" / "tools"),
                           capture_output=True, text=True, timeout=900)
        out = r.stdout + r.stderr
        ran = re.search(r"^Ran (\d+) tests?", out, re.M)
        if not ran or int(ran.group(1)) == 0:
            return "ERROR", f"no test ran for {test_id}: {out.strip()[-400:]}"
        if re.search(r"^OK\b", out, re.M):
            return "PASS", f"{ran.group(1)} test(s) OK"
        summary = re.search(r"^FAILED \(([^)]*)\)", out, re.M)
        if summary and "errors=" not in summary.group(1):
            first = re.search(r"^(?:AssertionError|FAIL): .*$", out, re.M)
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
    print(f"[mutate-docs-gate] commit {stage.commit[:12]} staged at {stage.wt}")
    try:
        verdicts = []
        for mutation in chosen:
            try:
                verdict, detail = control(stage, mutation, args.all)
            except Exception as exc:  # an anchor that did not take, a restore that failed
                verdict, detail = "ERROR", str(exc)
            print(f"[mutate-docs-gate] {verdict:<6} {mutation[0]} -> {mutation[1]}: {detail.splitlines()[0][:220] if detail else ''}")
            if not args.all:
                return CODE[verdict]
            verdicts.append(verdict)
        if "ERROR" in verdicts:
            print(f"[mutate-docs-gate] {len(verdicts)} controls: a control errored")
            return 2
        if "MISSED" in verdicts:
            print(f"[mutate-docs-gate] {len(verdicts)} controls: a control was MISSED")
            return 1
        print(f"[mutate-docs-gate] {len(verdicts)} controls: every control caught")
        return 0
    finally:
        stage.cleanup()


if __name__ == "__main__":
    sys.exit(main())
