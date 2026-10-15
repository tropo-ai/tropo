#!/usr/bin/env python3
"""AC6 of f015dcf61b39: the readers of the digest and studio memory move together.

usage: python3 -B vault/tools/tests/run_census_f015dcf61b39.py --tip <commit> --parent <commit> --out <file.json>

Runs each of the 17 suites that read the digest or studio memory, plus this slice's own suite, ALONE,
at the tip and at its parent, each in its own throwaway worktree with its own index, through the
Studio's runner (tropo-run-suites.py). Tracked files are restored before every run, so a suite that
rewrites a committed file cannot change the next one's verdict. Writes status, test count and the
first failing test per suite and commit, and prints each suite non-green at the tip and green at the
parent: those are findings before landing. Exit 1 when there is one, else 0.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SUITES = (
    "test_ac11_governed_uids_from_commit", "test_boot_packet_f015f142e521", "test_boot_read_report",
    "test_candidate_builder_parity", "test_compact_continue_boot_derivation", "test_compact_continue",
    "test_compact_continue_harness_surfaces", "test_companion_genesis_and_boot",
    "test_doc_currency_boot_derivations_one_home", "test_doc_release_currency_f01531595fbb",
    "test_memory_surfaces", "test_one_home_no_duplicates", "test_package_state_exclusions",
    "test_release_harness_preflight_v186", "test_ship_list", "test_v195_spine_a_render",
    "test_v1102_c3_f01507b9f314", "test_rule_trigger_f015dcf61b39",
)


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)


def run_suite(tree: Path, suite: str) -> dict:
    git("restore", "-q", "--worktree", ".", cwd=tree)
    try:
        done = subprocess.run([sys.executable, "vault/tools/tropo-run-suites.py", "--json", "--include-environmental",
                               "--include-slow", "--filter", suite], cwd=str(tree), capture_output=True, text=True,
                              timeout=1800)
    except subprocess.TimeoutExpired:
        return dict(status="TIMEOUT")
    try:
        data = json.loads(done.stdout)
        row = (data.get("results") or [{}])[0]
        return dict(status=row.get("status", "NO-MATCH"), tests=data.get("tests"), first=(row.get("detail") or "")[:300])
    except ValueError:
        return dict(status="RUNNER-OUTPUT-NOT-JSON", first=(done.stdout + done.stderr)[-300:])


def at(commit: str, tmp: Path) -> dict:
    tree = (tmp / commit).resolve()
    if git("worktree", "add", "-q", "--detach", str(tree), commit).returncode != 0:
        raise SystemExit(f"cannot check out {commit}")
    try:
        subprocess.run([sys.executable, "vault/tools/tropo-rebuild-index.py", "--apply"], cwd=str(tree),
                       capture_output=True, text=True, timeout=1800)
        return {suite: run_suite(tree, suite) for suite in SUITES}
    finally:
        git("worktree", "remove", "--force", str(tree))


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--tip", required=True)
    ap.add_argument("--parent", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="census-1b-")).resolve()
    try:
        tip, parent = at(args.tip, tmp), at(args.parent, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    findings = [s for s in SUITES if tip[s]["status"] != "green" and parent[s]["status"] == "green"]
    Path(args.out).write_text(json.dumps(dict(tip=args.tip, parent=args.parent, suites=SUITES,
                                              at_tip=tip, at_parent=parent, findings=findings), indent=1) + "\n")
    for s in SUITES:
        t, p = tip[s], parent[s]
        same = (t["status"], t.get("tests"), t.get("first")) == (p["status"], p.get("tests"), p.get("first"))
        print(f"{s:46s} tip {t['status']:6s} parent {p['status']:6s} {'identical' if same else ''}")
    print(f"findings (non-green at the tip, green at the parent): {findings or 'none'}")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
