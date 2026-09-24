#!/usr/bin/env python3
"""The END-TO-END pair for RULE 3 of f0152c17aaf0, as one re-runnable command.

    python3 -B vault/tools/tests/control_pair_refused_f0152c17aaf0.py
    python3 -B vault/tools/tests/control_pair_refused_f0152c17aaf0.py --keep

WHY IT IS A COMMITTED FIXTURE. The unit tests in
`test_verify_control_refused_f0152c17aaf0.py` prove `control_refused` reads the
marker. They do NOT prove the tool is wired to it — and a first draft of that file
tried to, by reimplementing the verdict branch and asserting on its own copy, which
passes whether or not the product is wired. That helper was deleted. THIS is the
artifact that proves the wiring, by running the real tool.

It is also the thing that makes this record's §Verification executable by a
non-author. talos-t87 learned that the hard way one increment earlier: he ran his
pair in all three directions and recorded it as prose in a commit message over a
scratch worktree he then deleted, so nobody else could check it. Studio pin
`f01551185fbb` — a commit message is not an artifact.

WHAT IT DOES. Makes a `--shared` clone in a temp dir (never the shared tree),
creates branches at the PRE-RULE-3 and CURED commits, plants the SAME refusing
control on the same live criterion in both, and runs each tree's OWN tropo-verify
against it with --no-receipt:

    PRE-RULE-3  refusing control  ->  pass         the hole; proves the mutation
                                                   is visible to the check's direction
    CURED       refusing control  ->  unverified   and must NOT be pass
    CURED       REAL control      ->  pass         the must-not-break half

The third leg is the one that matters most. A cure that read EVERY control as
refused would satisfy the first two and destroy the instrument (`f015c84ac47e`).

THE REFUSAL CONVENTION under test is metis-g143's, from
`control_ac1_f015578a82ba.sh`: a control that cannot aim prints `CONTROL REFUSED`
and exits 9, written so "a control that did not run can no longer be counted as one
that did". Before rule 3 nothing read it.

IT REFUSES rather than reporting a pass it did not earn: a leg whose verdict it
cannot read, or a clone it cannot make, is exit 2 with the reason, never a green.

Anyone may run it. It writes nothing to any run journal and touches no governed
substrate. Takes a few minutes — most of it is the criterion's own command.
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

#: The commit that introduced rule 3, and its parent. Pinned so the pair keeps
#: meaning the same thing as the tool moves on; update deliberately, never to
#: make a run go green.
CURED = "f02ab2895"
PRE_RULE_3 = "3c57dfe8e"

#: A live, already-passing criterion whose command is cheap (~25s), so the fixture
#: measures the CONTROL path and not a release build. Same target as the rules 1-2
#: pair, for the same reason.
SPEC_GLOB = "*f015cdfd8a8a*"
CRITERION = "AC4"
REAL_CONTROL = '      control: "bash vault/tools/tests/control_ac4_f015cdfd8a8a.sh"'

#: A control that refuses exactly as metis-g143's script does: says so, exits 9.
#: Nonzero AND talkative, which is what makes it invisible to rules 1 and 2 —
#: rule 1 sees a runnable command, rule 2 sees output.
REFUSING_CONTROL = (
    '      control: "echo \'CONTROL REFUSED: target is already absent; the control '
    'cannot be aimed and a non-zero exit here would be indistinguishable from the '
    'mutation working\' && exit 9"')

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
        # The must-not-break leg plants the control that is already there, so
        # there is nothing to commit and `git commit` exits 1 on an empty index.
        # The leg is MEANT to be a no-op; saying so is the honest form. (t87 hit
        # this on the sibling pair's first run and named it rather than papering.)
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

    tmp = Path(tempfile.mkdtemp(prefix="control-pair-refused-"))
    clone, scratch = tmp / "clone", tmp / "wt"
    print(f"clone: {clone}", file=sys.stderr)
    git("clone", "--shared", "--quiet", str(REPO), str(clone), cwd=REPO.parent)

    legs = [
        ("PRE-RULE-3, refusing control", "prerule3", PRE_RULE_3,
         REFUSING_CONTROL, "pass"),
        ("CURED, same refusing control", "cured", CURED,
         REFUSING_CONTROL, "unverified"),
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
    print(f"{'leg':42s} {'expect':12s} {'got':12s}")
    for label, expect, verdict, ok in results:
        print(f"{label:42s} {expect:12s} {str(verdict):12s} {'ok' if ok else '** FAIL **'}")
    print()

    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print("PAIR FAILED:", file=sys.stderr)
        for f in failures:
            print("  " + f, file=sys.stderr)
        return 2
    print("PAIR HOLDS: a control that refused is no longer counted as one that "
          "fired, and a real control still passes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
