#!/usr/bin/env python3
"""The END-TO-END control pair for f0152c17aaf0, as one re-runnable command.

    python3 -B vault/tools/tests/control_pair_f0152c17aaf0.py
    python3 -B vault/tools/tests/control_pair_f0152c17aaf0.py --keep   # leave the clone

WHY IT IS A COMMITTED FIXTURE AND NOT A COMMIT MESSAGE. talos-t87 ran this pair in
all three directions and recorded the result as PROSE in a commit message, over a
scratch clone he then deleted — so this record's own Verification method, "a
non-author runs the pair in both directions", was unexecutable by anyone but him.
argus-a191 measured that and refused it, correctly: the cure for "testimony read
as evidence" cannot itself rest on testimony. This file is the repair.

WHAT IT DOES. Makes a `--shared` clone in a temp dir (never the shared tree),
creates two branches from the PRE-CURE and CURED commits, plants the SAME literal
prose control on the same criterion in both, and runs each tree's own
tropo-verify against it with --no-receipt. Then it asserts the pair:

    PRE-CURE  must report  pass    <- the false pass; proves the mutation is
                                      visible to the check's direction
    CURED     must report  blind   <- and must NOT report pass
    CURED on a REAL control must still report pass   <- the must-not-break half

The third leg is the one that matters most: a cure that read EVERY control as
blind would satisfy the first two and destroy the instrument (f015c84ac47e).

IT REFUSES rather than reporting a pass it did not earn: a leg whose verdict it
cannot read, or a clone it cannot make, is exit 2 with the reason, never a green.

Anyone may run it. It writes nothing to any run journal and touches no governed
substrate. Takes a few minutes — most of it is the criteria's own commands.
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

#: The commit that introduced rules 1 and 2, and its parent. Pinned so the pair
#: keeps meaning the same thing as the tool moves on; update deliberately, never
#: to make a run go green.
CURED = "effb73e3a"
PRE_CURE = "cf3320001"

#: The criterion the prose is planted on. A live, already-passing pair whose
#: command is cheap (~25s), so the fixture measures the CONTROL path and not a
#: release build.
SPEC_GLOB = "*f015cdfd8a8a*"
CRITERION = "AC4"
REAL_CONTROL = '      control: "bash vault/tools/tests/control_ac4_f015cdfd8a8a.sh"'

#: The literal field from 6736d4d75. The unquoted `(` is what bash chokes on.
TODAYS_PROSE = (
    "Built and fired by metis-g143 as non-author, 2026-09-20, receipt at "
    "boards/metis/deletion-f015578a82ba-nonauthor-pass.md. THE CONTROL MUST REMOVE A "
    "LIVE DEPENDENCY OF THE RUNNING PROGRAM, and the aim is the whole point - "
    "tropo-release-folder.py loads its assembly code from the RUNNING CHECKOUT "
    "(spec_from_file_location on vault/tools/tropo-build-release.py)")

_VERDICT = re.compile(r"^\s+%s\s+(\S+)" % CRITERION, re.M)


def git(*args, cwd, check=True):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                          text=True, check=check)


def plant(clone: Path, control_line: str) -> None:
    spec = next((clone / "vault" / "files").glob(SPEC_GLOB))
    text = spec.read_text(encoding="utf-8")
    if text.count(REAL_CONTROL) != 1:
        raise SystemExit(f"CONTROL REFUSED: the control anchor is not unique in {spec.name}; "
                         f"re-aim this fixture rather than trusting its result")
    new_text = text.replace(REAL_CONTROL, control_line, 1)
    if new_text == text:
        # LEG 3 PLANTS THE CONTROL THAT IS ALREADY THERE — the must-not-break leg
        # runs the REAL control unchanged. There is nothing to commit, and `git
        # commit` exits 1 on an empty index. Found by running this fixture, which
        # failed on its first execution: I had written the repair for "proof that
        # was never run" and not run it. Not a no-op to paper over — the leg is
        # meant to be a no-op, and saying so is the honest form.
        return
    spec.write_text(new_text, encoding="utf-8")
    git("add", "--", str(spec.relative_to(clone)), cwd=clone)
    git("-c", "user.name=Pair", "-c", "user.email=pair@x.invalid",
        "commit", "-q", "-m", "planted control", cwd=clone)


def run_leg(clone: Path, branch: str, base: str, control_line: str,
            scratch: Path) -> tuple:
    """(verdict, output) for one leg, using THAT tree's own tropo-verify."""
    git("checkout", "-q", "-B", branch, base, cwd=clone)
    plant(clone, control_line)
    proc = subprocess.run(
        [sys.executable, str(clone / "vault" / "tools" / "tropo-verify.py"),
         "f015cdfd8a8a", "--criterion", CRITERION, "--as", "pair-fixture",
         "--no-receipt", "--root", str(clone), "--scratch", str(scratch / branch)],
        capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    found = _VERDICT.search(out)
    return (found.group(1) if found else None), out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true", help="leave the clone in place")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="control-pair-"))
    clone, scratch = tmp / "clone", tmp / "wt"
    print(f"clone: {clone}", file=sys.stderr)
    git("clone", "--shared", "--quiet", str(REPO), str(clone), cwd=REPO.parent)

    legs = [
        ("PRE-CURE, prose control", "precure", PRE_CURE,
         "      control: " + TODAYS_PROSE, "pass"),
        ("CURED, same prose control", "cured", CURED,
         "      control: " + TODAYS_PROSE, "blind"),
        ("CURED, a REAL control (must not break)", "cured-real", CURED,
         REAL_CONTROL, "pass"),
    ]
    results, failures = [], []
    for label, branch, base, control_line, expect in legs:
        verdict, out = run_leg(clone, branch, base, control_line, scratch)
        ok = verdict == expect
        results.append((label, expect, verdict, ok))
        if verdict is None:
            failures.append(f"{label}: could not read a verdict from the output:\n{out[-800:]}")
        elif not ok:
            failures.append(f"{label}: expected {expect}, got {verdict}")

    print()
    print(f"{'leg':42s} {'expect':8s} {'got':8s}")
    for label, expect, verdict, ok in results:
        print(f"{label:42s} {expect:8s} {str(verdict):8s} {'ok' if ok else '** FAIL **'}")
    print()

    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print("PAIR FAILED:", file=sys.stderr)
        for f in failures:
            print("  " + f, file=sys.stderr)
        return 2
    print("PAIR HOLDS: the cure catches today's case, and a real control still passes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
