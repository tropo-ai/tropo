#!/usr/bin/env python3
"""The WIRED control for f0157d692861, as one re-runnable command.

    python3 -B vault/tools/tests/control_tool_entry_f0157d692861.py
    python3 -B vault/tools/tests/control_tool_entry_f0157d692861.py --keep

WHAT THE RECORD ASKS FOR, verbatim: "point one binding's `entry` at a callable
that does not exist and require the new test to go red; point it at a real script
with a real callable and require green. A test that only passes on the current
tree proves nothing." And its Verification item 2: "the run log records a mutated
`entry` producing a red verdict, and its restoration producing green. A criterion
whose control has never fired does not count."

So this fires it, and prints the bytes.

WHY A COMMITTED FIXTURE RATHER THAN A COMMIT MESSAGE. Studio pin f01551185fbb: if
the only record that something ran is prose you wrote about your own work, you
have produced testimony and called it evidence. The record's verification method
is peer review — a non-author runs the control in both directions — so there has
to be something for a non-author to run.

WHAT IT DOES. Clones `--shared` into a temp dir (never the shared tree), edits
`tropo-build-release.py`'s PIPELINE_BINDINGS so `8654900a` names a callable that
is not there, and runs the suite in that clone:

    MUTATED, entry names a dead callable   -> the suite must FAIL
    RESTORED, entry names main()           -> the suite must PASS

THE MUTATION IS THE ONE THE DELETION WILL ACTUALLY MAKE. `main()` is KEEP only
for the current stage of f015578a82ba; its later stage removes the symbol. This
plants exactly that future state and requires the guard to see it.

IT REFUSES rather than reporting a pass it did not earn: a leg whose verdict it
cannot read, or a clone it cannot make, is exit 2 with the reason.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SUITE = "vault/tools/tests/test_tool_entry_resolves_f0157d692861.py"
TOOL = "vault/tools/tropo-build-release.py"

#: The live declaration, and the dead-callable version of it. Exact strings so a
#: drift in the tool's own text makes this fixture REFUSE rather than silently
#: plant nothing — the no-op that a previous fixture in this family shipped with.
REAL = '"entry": "tropo-build-release.py:main",'
DEAD = '"entry": "tropo-build-release.py:main_deleted_by_the_next_stage",'


def git(*args, cwd, check=True):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                          text=True, check=check)


def plant(clone: Path, old: str, new: str) -> None:
    path = clone / TOOL
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        raise SystemExit(
            f"CONTROL REFUSED: expected exactly one {old!r} in {TOOL}, found "
            f"{text.count(old)}. Re-aim this fixture rather than trusting its "
            f"result — a plant that matched nothing would make the mutated leg "
            f"identical to the restored one and the control would 'hold' while "
            f"proving nothing.")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def run_suite(clone: Path) -> tuple:
    proc = subprocess.run([sys.executable, "-B", str(clone / SUITE)],
                          cwd=str(clone), capture_output=True, text=True)
    out = proc.stdout + proc.stderr
    if "Ran " not in out:
        return None, out
    return proc.returncode == 0, out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true", help="leave the clone in place")
    args = ap.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="control-tool-entry-"))
    clone = tmp / "clone"
    print(f"clone: {clone}", file=sys.stderr)
    git("clone", "--shared", "--quiet", str(REPO), str(clone), cwd=REPO.parent)

    results, failures = [], []

    # LEG 1 — the mutation the deletion will make. The suite MUST go red.
    plant(clone, REAL, DEAD)
    green, out = run_suite(clone)
    results.append(("MUTATED, entry names a dead callable", "red",
                    "unreadable" if green is None else ("green" if green else "red")))
    if green is None:
        failures.append("MUTATED leg: could not read a verdict:\n" + out[-800:])
    elif green:
        failures.append("MUTATED leg: the suite passed with a dead entry — the "
                        "guard does not see the state it exists for")
    else:
        line = next((l for l in out.splitlines() if "which names" in l or "not a module-level" in l), "")
        if line:
            print("  caught:", line.strip()[:160], file=sys.stderr)

    # LEG 2 — restored. The suite MUST go green, or the check reds everything.
    plant(clone, DEAD, REAL)
    green, out = run_suite(clone)
    results.append(("RESTORED, entry names main()", "green",
                    "unreadable" if green is None else ("green" if green else "red")))
    if green is None:
        failures.append("RESTORED leg: could not read a verdict:\n" + out[-800:])
    elif not green:
        failures.append("RESTORED leg: the suite failed on a healthy tree — the "
                        "check reds a legitimate binding, which is how a gate "
                        "gets overridden into camouflage (f01518b9a6e7)")

    print()
    print(f"{'leg':40s} {'expect':8s} {'got':10s}")
    for label, expect, got in results:
        print(f"{label:40s} {expect:8s} {got:10s} {'ok' if expect == got else '** FAIL **'}")
    print()

    if not args.keep:
        shutil.rmtree(tmp, ignore_errors=True)

    if failures:
        print("CONTROL FAILED:", file=sys.stderr)
        for f in failures:
            print("  " + f, file=sys.stderr)
        return 2
    print("CONTROL HOLDS: the guard goes red on the exact symbol the deletion "
          "removes, and green on a healthy tree.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
