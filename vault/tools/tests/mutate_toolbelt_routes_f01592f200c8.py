#!/usr/bin/env python3
"""f01592f200c8 AC16: the mutation controls for the toolbelt's routes, shipped with its tests.

Each mutant is a regression a real hand could make, and each must turn its named test in
test_toolbelt_routes_f01592f200c8 RED BY AN ASSERTION: a red by import error, crash or timeout proves
nothing and counts as a miss. The unmutated copy must be green first, so every red is the mutant's own.

  (a) hint-not-rendered     the renderer stops appending the hint
  (b) hint-cut              the hint is cut at 150 characters, as the trigger is (the defect itself)
  (c) trailing-space        an entry with no hint gains a trailing space (32 lines depend on it)
  (d) release-hint-dropped  someone removes the roadmap hint
  (e) scope-invocation-reset  someone resets the scope invocation to the bare command
  (f) amend-route-shortened someone shortens the check-one hint and drops the amendment tool
  (g) emit-invocation-only  the emit's invocation loses `--work <uid>`, its hint stays
  (h) emit-hint-only        the emit's hint is removed, its invocation stays
  (i) belt-not-regenerated  a hint is in the tool but the committed belt lacks it
  (j) trigger-refolded      the read report's trigger_description is folded onto two lines again

    env -u PYTHONPATH python3 -B vault/tools/tests/mutate_toolbelt_routes_f01592f200c8.py

Works on a throwaway copy (the generator, the eight tools the routes live in, lib/, the test, and the
four files the tests read beside them); the real tree is never edited. Each mutant's anchor must occur
EXACTLY once in its file. The copy's file is restored after every mutant whatever happens, a SIGTERM,
SIGINT or SIGHUP included, and the copy is removed at the end. Exit 0 only when the baseline is green
and every mutant is caught by an assertion.
"""
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
ROOT = SRC.parents[1]                                # the Studio
GEN = "vault/tools/tropo-generate-capability-catalogs.py"
TEST = "test_toolbelt_routes_f01592f200c8"
T = f"tests.{TEST}."

TOOLS = ("tropo-generate-capability-catalogs.py", "tropo-compact-continue.py", "tropo-vault-search.py",
         "tropo-scope.py", "tropo-emit-event.py", "tropo-roadmap.py", "tropo-check-one.py",
         "tropo-boot-read-report.py", "tropo-bounded-amend.py")
BESIDE = ("RELEASING.md", "vault/capsules/tropo-task.capsule.md", ".tropo/toolbelt.md")

JOIN = '" ".join(part for part in (_belt_trigger(e), _belt_hint(e)) if part)'
HINT_RETURN = 'return " ".join(str(e.get("belt_hint") or "").split())'
RELEASE_HINT = 'belt_hint: "Shipping procedure: RELEASING.md at the Studio root."\n'
SCOPE_INVOCATION = ('belt_invocation: "python3 vault/tools/tropo-scope.py (--existing <uid> | --new task '
                    '--title \\"<t>\\" --author <you>) --as <you>"\n')
AMEND = "`tropo-bounded-amend.py <before> <after> <anchor> --allow ACn --note <why>`"
EMIT_INVOCATION = 'belt_invocation: "python3 vault/tools/tropo-emit-event.py --as <name> --work <uid> ..."'
EMIT_HINT = 'belt_hint: "`--work` names the record the event is about."\n'
FOLDED = ("trigger_description: Run begin before declared boot reads and report before the greeting, "
          "with the same explicit window token; unsupported harnesses report unobservable.")

# (name, file relative to the Studio, anchor, replacement, the test that must go red)
MUTATIONS = [
    ("(a) hint-not-rendered: the renderer stops appending the hint",
     GEN, JOIN, JOIN.replace("(_belt_trigger(e), _belt_hint(e))", "(_belt_trigger(e),)"),
     "HintRendering.test_the_hint_follows_the_trigger_on_the_same_line"),
    ("(b) hint-cut: the hint is cut at 150 characters like the trigger",
     GEN, HINT_RETURN, HINT_RETURN + "[:150]",
     "HintRendering.test_a_long_hint_is_never_cut"),
    ("(c) trailing-space: an entry with no hint gains a trailing space",
     GEN, JOIN, JOIN.replace(" if part)", ")"),
     "HintRendering.test_no_hint_renders_exactly_as_before"),
    ("(d) release-hint-dropped: the roadmap hint is removed",
     "vault/tools/tropo-roadmap.py", RELEASE_HINT, "",
     "RealRoutes.test_every_failed_route_is_on_its_tools_line"),
    ("(e) scope-invocation-reset: scope's belt_invocation is removed",
     "vault/tools/tropo-scope.py", SCOPE_INVOCATION, "",
     "RealRoutes.test_every_failed_route_is_on_its_tools_line"),
    ("(f) amend-route-shortened: check-one's hint drops the amendment tool",
     "vault/tools/tropo-check-one.py", AMEND, "the amendment tool",
     "RealRoutes.test_every_failed_route_is_on_its_tools_line"),
    ("(g) emit-invocation-only: the invocation loses --work <uid>, the hint stays",
     "vault/tools/tropo-emit-event.py", EMIT_INVOCATION,
     EMIT_INVOCATION.replace(" --work <uid>", ""),
     "RealRoutes.test_every_failed_route_is_on_its_tools_line"),
    ("(h) emit-hint-only: the hint is removed, the invocation stays",
     "vault/tools/tropo-emit-event.py", EMIT_HINT, "",
     "RealRoutes.test_every_failed_route_is_on_its_tools_line"),
    ("(i) belt-not-regenerated: the tool has the hint, the committed belt does not",
     ".tropo/toolbelt.md", " Shipping procedure: RELEASING.md at the Studio root.", "",
     "RealRoutes.test_the_committed_belt_carries_them_too"),
    ("(j) trigger-refolded: the read report's trigger_description is on two lines again",
     "vault/tools/tropo-boot-read-report.py", FOLDED,
     FOLDED.replace("greeting, with", "greeting,\n  with"),
     "RealRoutes.test_no_line_ends_in_a_dangling_comma"),
]


class Stopped(Exception):
    """A signal arrived: unwind through every finally, which restores the copy."""


def _stop(signum, _frame):
    raise Stopped(f"signal {signum}")


def stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    (tools / "tests").mkdir(parents=True)
    for name in TOOLS:
        shutil.copy(SRC / name, tools / name)
    shutil.copytree(SRC / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("__init__.py", f"{TEST}.py"):
        shutil.copy(SRC / "tests" / name, tools / "tests" / name)
    for rel in BESIDE:
        (studio / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, studio / rel)
    return studio


def run(studio: Path, *tests: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", *tests], cwd=str(studio / "vault" / "tools"),
                              env=env, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None


def verdict(cp) -> str:
    """unittest's own summary line, never the whole output: an assertion message can quote text that
    contains 'errors=' and a whole-text match would read a clean assertion red as an error."""
    if cp is None:
        return "TIMED OUT"
    ran = re.findall(r"^Ran (\d+) tests? in ", cp.stderr, re.M)
    if not ran or int(ran[-1]) == 0:
        return "NO TESTS RAN"
    summary = [ln for ln in cp.stderr.splitlines() if ln.startswith(("OK", "FAILED ("))]
    if not summary:
        return "INDETERMINATE"
    counts = dict((k, int(v)) for k, v in re.findall(r"(\w+)=(\d+)", summary[-1]))
    if counts.get("errors") or counts.get("skipped"):
        return "RED BY ERROR OR SKIP"
    if cp.returncode == 0 and summary[-1].startswith("OK"):
        return "GREEN"
    if cp.returncode != 0 and counts.get("failures"):
        return "RED BY ASSERTION"
    return "INDETERMINATE"


def main() -> int:
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stop)
    work = Path(tempfile.mkdtemp(prefix="mutate-f01592f200c8-"))
    try:
        studio = stage(work)
        baseline = run(studio, f"tests.{TEST}")
        print("baseline (unmutated copy, the whole class):", verdict(baseline))
        if verdict(baseline) != "GREEN":
            print("" if baseline is None else baseline.stderr[-2500:])
            return 2
        missed = 0
        for name, rel, old, new, test in MUTATIONS:
            path = studio / rel
            original = path.read_text(encoding="utf-8")
            found = original.count(old)
            if found != 1:
                print(f"BROKEN MUTANT     {name}: its anchor occurs {found} times in {rel}, not exactly once")
                missed += 1
                continue
            try:
                path.write_text(original.replace(old, new), encoding="utf-8")
                cp = run(studio, T + test)
            finally:
                path.write_text(original, encoding="utf-8")
            outcome = verdict(cp)
            if outcome != "RED BY ASSERTION":
                missed += 1
            print(f"{outcome:20} {name}\n                     -> {test.split('.')[-1]}")
            why = "" if cp is None else next(
                (ln for ln in cp.stderr.splitlines() if ln.startswith("AssertionError")), "")
            if why:
                print(f"                     {why[:170]}")
            if path.read_text(encoding="utf-8") != original:
                print(f"NOT RESTORED      {rel}")
                missed += 1
        print(f"mutants missed: {missed} of {len(MUTATIONS)}")
        return 1 if missed else 0
    except Stopped as stop:
        print(f"stopped by {stop}; the copy was restored and is being removed", file=sys.stderr)
        return 130
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
