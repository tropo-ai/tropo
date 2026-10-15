#!/usr/bin/env python3
"""f01553573895: the mutation controls for the toolbelt's crew directory, shipped with its tests.

Each mutant is a regression a real hand could make, and each one removes a rule of Argus A209's ruling
from `collect_crew` in tropo-generate-capability-catalogs.py. Each must turn exactly its named test in
test_toolbelt_crew_f01553573895 RED BY AN ASSERTION: a red by import error, crash or timeout proves
nothing and counts as a miss. The unmutated copy must be green first, so every red is the mutant's own.

    (a) status-read          the collector reads `status` (the rejected first fix, ce5f6df7b)
    (b) last-line            it reads the lineage file's last line instead of the generation
    (c) archive-ignored      it ignores `state: archived`
    (d) birth-test-dropped   it drops the lineage-has-a-birth test
    (e) party-loose          it reads `party_uid` truthiness loosely (accepts the text "null")

    env -u PYTHONPATH python3 -B vault/tools/tests/mutate_toolbelt_crew_f01553573895.py

Works on a throwaway copy (the generator, tropo-lineage.py, lib/ and the test); the real tree is never
edited. Each mutant's anchor must occur EXACTLY once. The copy's generator is restored after every
mutant whatever happens, a SIGTERM, SIGINT or SIGHUP included, and the copy is removed at the end.
Exit 0 only when the baseline is green and every mutant is caught by an assertion.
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
TOOL = "tropo-generate-capability-catalogs.py"
TEST = "test_toolbelt_crew_f01553573895"
T = f"tests.{TEST}."

ARCHIVED = ('        if _scalar(fm.get("state")).lower() == "archived":\n'
            '            continue\n')

MUTATIONS = [
    ("(a) status-read: the collector reads status, the rejected first fix",
     ARCHIVED,
     ARCHIVED + '        if _scalar(fm.get("status")).lower() != "active":\n'
                '            continue\n',
     "CrewWalk.test_a_retired_session_stays_listed_between_sessions_with_its_generation_and_date"),
    ("(b) last-line: the lineage file's last line decides, not the generation",
     "        live = lineage.current(lines)\n",
     '        live = dict(lines[-1], retired=lines[-1].get("t") != "born") if lines else None\n',
     "LateWrittenPredecessorRetirement."
     "test_a_predecessor_retirement_written_after_the_successor_birth_leaves_the_agent_live"),
    ("(c) archive-ignored: state: archived is not read",
     ARCHIVED,
     "",
     "CrewWalk.test_an_archived_entry_leaves_the_directory"),
    ("(d) birth-test-dropped: a lineage without a birth is listed",
     "        if live is None:  # no birth in the lineage: never commissioned, not crew\n"
     "            continue\n",
     "",
     "CrewWalk.test_an_entry_with_no_lineage_is_not_listed"),
    ("(e) party-loose: party_uid read by truthiness, so the text null is a party",
     'slug, party = _scalar(fm.get("agent")), _scalar(fm.get("party_uid"))',
     'slug, party = _scalar(fm.get("agent")), str(fm.get("party_uid") or "")',
     "CrewWalk.test_an_entry_with_a_null_party_is_not_listed"),
]


class Stopped(Exception):
    """A signal arrived: unwind through every finally, which restores the copy."""


def _stop(signum, _frame):
    raise Stopped(f"signal {signum}")


def stage(work: Path) -> Path:
    tools = work / "studio" / "vault" / "tools"
    (tools / "tests").mkdir(parents=True)
    for name in (TOOL, "tropo-lineage.py"):
        shutil.copy(SRC / name, tools / name)
    shutil.copytree(SRC / "lib", tools / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("__init__.py", "git_env.py", f"{TEST}.py"):
        shutil.copy(SRC / "tests" / name, tools / "tests" / name)
    return tools


def run(tools: Path, *tests: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k != "PYTHONPATH"}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", *tests], cwd=str(tools), env=env,
                              capture_output=True, text=True, timeout=600)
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
    work = Path(tempfile.mkdtemp(prefix="mutate-f01553573895-"))
    try:
        tools = stage(work)
        path = tools / TOOL
        original = path.read_text(encoding="utf-8")
        baseline = run(tools, *(T + test for *_, test in MUTATIONS))
        print("baseline (unmutated copy, the five named tests):", verdict(baseline))
        if verdict(baseline) != "GREEN":
            print("" if baseline is None else baseline.stderr[-2000:])
            return 2
        missed = 0
        for name, old, new, test in MUTATIONS:
            found = original.count(old)
            if found != 1:
                print(f"BROKEN MUTANT     {name}: its anchor occurs {found} times, not exactly once")
                missed += 1
                continue
            try:
                path.write_text(original.replace(old, new), encoding="utf-8")
                cp = run(tools, T + test)
            finally:
                path.write_text(original, encoding="utf-8")
            outcome = verdict(cp)
            if outcome != "RED BY ASSERTION":
                missed += 1
            print(f"{outcome:18} {name}\n                   -> {test.split('.')[-1]}")
            why = "" if cp is None else next(
                (ln for ln in cp.stderr.splitlines() if ln.startswith("AssertionError")), "")
            if why:
                print(f"                   {why[:160]}")
        restored = path.read_text(encoding="utf-8") == original
        print("copy restored after the last mutant:", restored)
        print(f"mutants missed: {missed} of {len(MUTATIONS)}")
        return 1 if missed or not restored else 0
    except Stopped as stop:
        print(f"stopped by {stop}; the copy was restored and is being removed", file=sys.stderr)
        return 130
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
