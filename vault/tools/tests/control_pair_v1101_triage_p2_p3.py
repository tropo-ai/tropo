#!/usr/bin/env python3
"""v1.101 final-suite triage P2 (f0153feaae2c) and P3 (f015d0f914e6): the two pairs.

Both run the COMMITTED suites in a throwaway `git worktree add --detach HEAD` outside this
tree. A suite is launched the way the suite runner's run_one launches it: `python3 <suite>`,
cwd the Studio root, and the environment from the runner's own _suite_env(), loaded from
the throwaway worktree. So nothing here re-creates the runner's environment by hand, and
the real tree is never edited.

    python3 -B vault/tools/tests/control_pair_v1101_triage_p2_p3.py --all

  --p2  test_suite_evidence_folder is GREEN with no marker, and GREEN with an inherited
        TROPO_SUITE_CAPTURE_ACTIVE. Then, with the module's scrub deleted in the throwaway
        worktree, the inherited-marker run is RED with exactly the 15 identities the v1.101
        capture recorded (boards/talos/v1101/final-suite-triage/p2/).
  --p3  test_fire_refuses_without_tty passes. Then, with the fixture's copy of the lib
        deleted, it ERRORS with FileNotFoundError naming vault/tools/lib/suite_capture.py,
        as it did in the v1.101 capture.

Exit 0 only when every leg holds. A leg that cannot run, an anchor that does not match
exactly once, or a red for any other reason is never reported as holding.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

STUDIO = Path(__file__).resolve().parents[3]
RUNNER = "vault/tools/tropo-run-suites.py"
NESTED_ENV = "TROPO_SUITE_CAPTURE_ACTIVE"
MARKER = "0123456789abcdef"

P2_SUITE = "vault/tools/tests/test_suite_evidence_folder.py"
P2_SCRUB = ("    _INHERITED_MARKER.append(os.environ.pop(sc.NESTED_ENV, None))\n",
            "    _INHERITED_MARKER.append(None)\n")
#: The v1.101 capture's 15, as T94 recorded them in the runner's environment, and
#: byte-identical to the capture's (inherited-marker.failing-identities.txt).
P2_IDENTITIES = frozenset({
    "ERROR: test_no_origin_records_local_only_and_proceeds (__main__.S5PreparedRoot)",
    "FAIL: test_THE_CONTROL_without_the_fetch_the_same_suite_is_red (__main__.S5PreparedRoot)",
    "FAIL: test_a_capture_handed_a_git_worktrees_gitfile_as_repo_completes (__main__.S7FolderAndCaller)",
    "FAIL: test_a_changed_index_hash_is_incomplete (__main__.S4WritesDuringRun)",
    "FAIL: test_a_failed_probe_is_incomplete_naming_it_and_every_identity_keeps_its_class (__main__.S6ProbesRecorded)",
    "FAIL: test_a_full_root_runs_the_index_preparation_scrubbed_and_records_hashes (__main__.S5PreparedRoot)",
    "FAIL: test_a_generated_write_stays_complete_and_is_recorded (__main__.S4WritesDuringRun)",
    "FAIL: test_a_linked_worktrees_gitfile_captures_as_its_clone_does (__main__.S5PreparedRoot)",
    "FAIL: test_a_shallow_root_is_incomplete_naming_it (__main__.S5PreparedRoot)",
    "FAIL: test_an_outer_capture_over_a_nested_build_runs_one_sweep (__main__.S9NoRecursion)",
    "FAIL: test_each_unknown_write_is_incomplete_naming_its_path_and_nothing_is_cleaned (__main__.S4WritesDuringRun) (write='ignored non-generated')",
    "FAIL: test_each_unknown_write_is_incomplete_naming_its_path_and_nothing_is_cleaned (__main__.S4WritesDuringRun) (write='new conftest')",
    "FAIL: test_each_unknown_write_is_incomplete_naming_its_path_and_nothing_is_cleaned (__main__.S4WritesDuringRun) (write='tracked test input')",
    "FAIL: test_passing_probes_leave_the_same_run_complete (__main__.S6ProbesRecorded)",
    "FAIL: test_the_side_branch_commit_reaches_a_suites_own_bare_clone (__main__.S5PreparedRoot)",
})

P3_SUITE = "vault/tools/tests/test_release_coupling_fbe50871.py"
P3_TEST = "TestPublishReleaseFireAndDeferGates.test_fire_refuses_without_tty"
P3_COPY = ('        shutil.copy2(_VAULT_TOOLS / "lib" / "suite_capture.py", fake_lib / "suite_capture.py")\n',
           "        pass\n")
P3_CAUSE = re.compile(r"FileNotFoundError: .*/fake-studio/vault/tools/lib/suite_capture\.py")


def _git_env() -> dict:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _runner_env(worktree: Path, marker: str | None) -> dict:
    spec = importlib.util.spec_from_file_location("tropo_run_suites_control", worktree / RUNNER)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    env = runner._suite_env()
    env.pop(NESTED_ENV, None)
    if marker is not None:
        env[NESTED_ENV] = marker
    return env


def _run(worktree: Path, suite: str, *args: str, marker: str | None = None) -> str:
    done = subprocess.run([sys.executable, str(worktree / suite), *args], cwd=str(worktree),
                          env=_runner_env(worktree, marker), capture_output=True, text=True,
                          timeout=900)
    return done.stdout + done.stderr


def _ran(out: str) -> int:
    counts = re.findall(r"^Ran (\d+) tests? in ", out, re.M)
    return int(counts[-1]) if counts else 0


def _identities(out: str) -> set:
    return set(re.findall(r"^((?:FAIL|ERROR): .+)$", out, re.M))


def _mutate(worktree: Path, rel: str, old: str, new: str) -> str | None:
    path = worktree / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"anchor appears {text.count(old)} times in {rel}"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return None


def _green(out: str) -> bool:
    return _ran(out) > 0 and re.search(r"^OK\b", out, re.M) is not None


def p2(worktree: Path) -> list:
    legs = []
    out = _run(worktree, P2_SUITE)
    legs.append(("P2  no marker", _green(out), f"Ran {_ran(out)}, {len(_identities(out))} red"))
    out = _run(worktree, P2_SUITE, marker=MARKER)
    legs.append(("P2  inherited marker", _green(out), f"Ran {_ran(out)}, {len(_identities(out))} red"))
    broken = _mutate(worktree, P2_SUITE, *P2_SCRUB)
    if broken:
        return legs + [("P2  scrub deleted", False, f"BROKEN MUTATION: {broken}")]
    out = _run(worktree, P2_SUITE, marker=MARKER)
    got = _identities(out)
    exact = got == P2_IDENTITIES
    detail = (f"RED, {len(got)} identities, exactly the v1.101 capture's" if exact else
              f"Ran {_ran(out)}; missing {sorted(P2_IDENTITIES - got)}; extra {sorted(got - P2_IDENTITIES)}")
    return legs + [("P2  scrub deleted", exact and _ran(out) > 0, detail)]


def p3(worktree: Path) -> list:
    legs = []
    out = _run(worktree, P3_SUITE, P3_TEST)
    legs.append(("P3  as committed", _green(out) and _ran(out) == 1, f"Ran {_ran(out)}"))
    broken = _mutate(worktree, P3_SUITE, *P3_COPY)
    if broken:
        return legs + [("P3  lib copy deleted", False, f"BROKEN MUTATION: {broken}")]
    out = _run(worktree, P3_SUITE, P3_TEST)
    errored = (_identities(out) == {f"ERROR: test_fire_refuses_without_tty "
                                    f"(__main__.TestPublishReleaseFireAndDeferGates)"}
               and P3_CAUSE.search(out) is not None)
    cause = P3_CAUSE.search(out)
    return legs + [("P3  lib copy deleted", errored,
                    f"ERROR, {cause.group(0).split('/fake-studio/')[-1]}" if errored
                    else f"Ran {_ran(out)}; red {sorted(_identities(out))}")]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--p2", action="store_true")
    parser.add_argument("--p3", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if not (args.p2 or args.p3 or args.all):
        parser.error("give --p2, --p3 or --all")
    legs = []
    with tempfile.TemporaryDirectory(prefix="control-v1101-p2-p3-") as tmp:
        worktree = Path(tmp) / "wt"
        subprocess.run(["git", "-C", str(STUDIO), "worktree", "add", "--detach", "-q",
                        str(worktree), "HEAD"], env=_git_env(), check=True)
        try:
            head = subprocess.run(["git", "-C", str(worktree), "log", "-1", "--format=%h"],
                                  env=_git_env(), capture_output=True, text=True).stdout.strip()
            print(f"throwaway worktree at HEAD {head}")
            if args.p2 or args.all:
                legs += p2(worktree)
            if args.p3 or args.all:
                legs += p3(worktree)
        finally:
            subprocess.run(["git", "-C", str(STUDIO), "worktree", "remove", "--force",
                            str(worktree)], env=_git_env(), check=False)
    for name, held, detail in legs:
        print(f"{name:22} {'HOLDS' if held else 'DOES NOT HOLD':14} {detail}")
    held = sum(1 for _, ok, _ in legs if ok)
    print(f"holding: {held} of {len(legs)}")
    return 0 if held == len(legs) else 1


if __name__ == "__main__":
    sys.exit(main())
