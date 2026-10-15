#!/usr/bin/env python3
"""Mutation driver for the RED-capture classes of test_census_runner_f0154b0493ed.py (B2 of Argus 2618; Talos T112).

    mutate_census_red_capture_f0154b0493ed.py            baseline, then every mutant: each must turn the suite RED
    mutate_census_red_capture_f0154b0493ed.py --check    count only: print each mutant and how often its anchor is found
    mutate_census_red_capture_f0154b0493ed.py --logs DIR keep the raw output of every leg in DIR (default: a scratch folder)

A mutant is graded RED only when the suite reports failures and NO errors (an error is a mutant that broke the harness, not
one the controls caught). A mutation must take: every anchor is found exactly once and the text changes. The mutation is made
in a SCRATCH COPY of the census, its test file and the real runner, so the real tree is never edited. The classes run are
the ones that reach the direct run (ReadersAgree reads the whole Studio and is not a reader of this change).
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
CENSUS = "run_census_f0154b0493ed.py"
SUITE = "test_census_runner_f0154b0493ed.py"
RUNNER = "tropo-run-suites.py"
CLASSES = ["Verdict", "RunSuiteEvidence", "OwnEnvironment", "PytestEvidence", "CensusEndToEnd", "CensusOnAThrowawayRepo"]

# (label, anchor, replacement). Every anchor is a whole line (or lines) of run_census_f0154b0493ed.py found exactly once.
MUTANTS = [
    ("M1 the direct run takes the bare environment (the old fallback)",
     "            env = runner_env(worktree)\n", "            env = clean_env()\n"),
    ("M2 the runner's pytest measurement is not followed",
     "            if silent_script_run(direct):\n", "            if False:\n"),
    ("M3 the environment is a constant, not read from the worktree's own runner",
     "            env = json.loads(proc.stdout)\n",
     "            env = {'PYTHONPATH': str(Path(worktree)) + os.pathsep + str(Path(worktree) / 'vault' / 'tools'),\n"
     "                   'TROPO_ORIGIN': 'test'}\n"),
    ("M4 the caller's PYTHONPATH is kept in front of the runner's",
     "        base = clean_env()\n", "        base = dict(os.environ)\n"),
    ("M5 TMPDIR is left pointing at the census's own folder",
     '        if "TMPDIR" in base:\n            env["TMPDIR"] = base["TMPDIR"]\n        else:\n            env.pop("TMPDIR", None)\n',
     "        pass\n"),
    ("M6 the runner environments are never released",
     "        release_runner_env()\n", "        pass\n"),
    ("M7 a runner that will not say is answered with the bare environment",
     "            env = runner_env(worktree)\n",
     "            try:\n                env = runner_env(worktree)\n            except RunnerEnvUnavailable:\n"
     "                env = clean_env()\n"),
    ("M8 the pytest test count is not compared with the runner's",
     '    return (tests > 0 and tests == row.get("tests") and bool(lines)', "    return (tests > 0 and bool(lines)"),
    ("M9 the pytest failed count is not compared with the names",
     '            and sum(line.startswith("FAILED ") for line in lines) == counts.get("failed", 0)\n', ""),
    ("M10 the pytest error count is not compared with the names",
     '            and sum(line.startswith("ERROR ") for line in lines) == counts.get("error", 0) + counts.get("errors", 0))\n',
     "            )\n"),
    ("M11 the whole pytest output is read, not the short summary",
     "    for line in output[marker:].splitlines()[1:]:\n", "    for line in output.splitlines():\n"),
    ("M12 a node id keeps the message",
     '            names.append(kind + " " + pytest_node_id(tail))\n', '            names.append(kind + " " + tail.rstrip())\n'),
    ("M13 a pytest capture is judged by the unittest rule",
     '    if direct.get("harness") == "pytest":\n        return complete_pytest_evidence(row, direct)\n', ""),
    ("M14 a parameter id may not hold the separator",
     '        elif depth == 0 and text.startswith(" - ", index):\n', '        elif text.startswith(" - ", index):\n'),
    ("M15 a skipped test is counted as a test",
     'PYTEST_COUNTED = ("passed", "failed", "error", "errors", "xfailed", "xpassed")\n',
     'PYTEST_COUNTED = ("passed", "failed", "error", "errors", "xfailed", "xpassed", "skipped")\n'),
    ("M16 one runner environment serves every worktree",
     "    key = str(Path(worktree))\n", '    key = "one"\n'),
    ("M17 an unknown word in the pytest footer is read as a count of nothing",
     "        if word in counts or word not in PYTEST_COUNTED + PYTEST_UNCOUNTED:\n", "        if word in counts:\n"),
    ("M18 a pytest capture that did not exit 1 can still be complete",
     '    if direct.get("returncode") != 1 or direct.get("timed_out") is not False:\n        return False\n    if direct.get("harness")',
     '    if direct.get("timed_out") is not False:\n        return False\n    if direct.get("harness")'),
]


def run_suite(scratch, logs, label):
    proc = subprocess.run([sys.executable, "-B", str(scratch / "vault/tools/tests" / SUITE), *CLASSES], cwd=str(scratch),
                          capture_output=True, text=True, timeout=900, env=_env())
    out = proc.stdout + proc.stderr
    if logs is not None:
        (logs / (re.sub(r"[^A-Za-z0-9]+", "-", label)[:60] + ".log")).write_text(out)
    failures = re.search(r"failures=(\d+)", out)
    errors = re.search(r"errors=(\d+)", out)
    return proc.returncode, int(failures.group(1)) if failures else 0, int(errors.group(1)) if errors else 0, out


def _env():
    import os
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--logs")
    args = ap.parse_args(argv)
    text = (HERE / CENSUS).read_text(encoding="utf-8")
    bad = 0
    for label, anchor, new in MUTANTS:
        found = text.count(anchor)
        took = found == 1 and text.replace(anchor, new, 1) != text
        print("{:<5} anchors {} {}".format(label.split(" ")[0], found, "ok" if took else "DOES NOT TAKE"))
        bad += 0 if took else 1
    if args.check or bad:
        return 1 if bad else 0
    scratch = Path(tempfile.mkdtemp(prefix="mutate-census-"))
    logs = Path(args.logs) if args.logs else scratch / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    try:
        (scratch / "vault/tools/tests").mkdir(parents=True)
        for name in (CENSUS, SUITE):
            shutil.copy(HERE / name, scratch / "vault/tools/tests" / name)
        shutil.copy(TOOLS / RUNNER, scratch / "vault/tools" / RUNNER)
        code, failures, errors, _out = run_suite(scratch, logs, "baseline")
        print("baseline: exit {} failures {} errors {}".format(code, failures, errors))
        if code != 0:
            print("the baseline is not green: no mutant means anything")
            return 2
        survived, harness = [], []
        for label, anchor, new in MUTANTS:
            (scratch / "vault/tools/tests" / CENSUS).write_text(text.replace(anchor, new, 1), encoding="utf-8")
            code, failures, errors, _out = run_suite(scratch, logs, label)
            verdict = "RED" if failures and not errors else ("ERROR" if errors else "SURVIVED")
            print("{:<5} {:<8} failures {} errors {}  {}".format(label.split(" ")[0], verdict, failures, errors, label))
            if verdict == "SURVIVED":
                survived.append(label)
            elif verdict == "ERROR":
                harness.append(label)
        (scratch / "vault/tools/tests" / CENSUS).write_text(text, encoding="utf-8")
        print("{} mutants: {} red, {} survived, {} broke the harness".format(
            len(MUTANTS), len(MUTANTS) - len(survived) - len(harness), len(survived), len(harness)))
        for label in survived + harness:
            print("  NOT CAUGHT:", label)
        return 0 if not survived and not harness else 1
    finally:
        if args.logs is None:
            shutil.rmtree(scratch, ignore_errors=True)
        else:
            shutil.rmtree(scratch / "vault", ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
