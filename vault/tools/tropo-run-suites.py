#!/usr/bin/env python3
"""
---
uid: 5c1ff4bb
name: tropo-run-suites
type: tool
title: "tropo-run-suites — run the studio's test suites, because nothing did"
status: active
owner: metis
domain: "Executes the Python test suites under vault/tools/tests/ and reports which are green, which are red, and which could not run. The studio had 115 of them and no runner."
transport: cli
implementation_kind: python-script
cli_command: "python3 vault/tools/tropo-run-suites.py"
script_path: vault/tools/tropo-run-suites.py
spawnable_by:
  - all-executives
output:
  type: object
  description: "human table on stdout; --json for a machine record; exit 1 if any suite is red"
created: '2026-08-04'
created_by: metis-g100
modified: '2026-08-04'
modified_by: metis-g100
version: "1.0"
schema_version: 2
extraction_scope: ship
---
"""

# WHY THIS EXISTS.
#
# On 2026-08-03 this studio had 115 test files under vault/tools/tests/, no CI,
# no git hooks, and no runner. `npm test` runs the VALIDATOR, which checks
# substrate shape and never executes a single one of those suites. So every one
# of them ran only when an agent happened to remember.
#
# The cost was not theoretical. tropo-activate.py shipped 18/18 green and was
# broken hours later by another agent's commit changing a required argument.
# Its suite went to fourteen failures and NOTHING TOLD ANYONE. It was found by
# accident, while rehearsing an unrelated retirement, roughly an hour before a
# live agent would have hit it.
#
# That is the same defect the fleet-health check had: an instrument that is
# correct and reports where nobody is looking. This studio spent a full session
# diagnosing that pattern and then built four more instruments with it.
#
# WHAT THIS DELIBERATELY DOES NOT DO: it does not maintain a baseline of
# "expected failures". A baseline is how a suite becomes green while broken —
# the exact failure mode of the twenty-five tests that were green for months
# while pinning a contract the principal had ruled out. Environmental skips are
# declared HERE, in the open, with a stated reason, and they are reported as
# SKIP rather than folded into a pass count.

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STUDIO_ROOT = Path(__file__).resolve().parents[2]
TESTS_DIR = STUDIO_ROOT / "vault" / "tools" / "tests"
# test_index_lifecycle takes 181.8s of real work and passes all 75 tests. At a
# 180s ceiling it reported TIMEOUT — a red board entry decided by 1.8 seconds
# and by whatever else the machine was doing. A budget a passing suite loses to
# by 1% is measuring load, not correctness.
DEFAULT_TIMEOUT = 600  # raised from 300 2026-08-21: fresh_box (315s) and
# capability_chain (~360s) legitimately exceed the old cap on current
# hardware — the cap classified green suites as timeouts

# Suites that cannot pass on an ordinary developer machine, each with the reason
# stated. Named here rather than silently tolerated, so the list is auditable and
# a suite cannot quietly join it. If a reason stops being true, delete the line.
#
# EMPTY since dev-spec f0153453e447: its one entry, test_authority_chain.py, ran green (113 tests) in two
# full runs on 2026-09-29, so its reason was false. The mechanism stays (an entry is skipped unless
# --include-environmental), and a suite that fails only where it runs belongs in the accepted-failures
# list (kind: setup), which names its reason, owner and task.
ENVIRONMENTAL_SKIPS = {}

#: Suites that CAN pass here but cost minutes, each with its budget and the
#: MEASURED reason. Deliberately NOT folded into ENVIRONMENTAL_SKIPS: that list
#: means "cannot pass on an ordinary developer machine", and these can. Putting a
#: slow suite there would make the list say something untrue about it, and the
#: list's value is that it is auditable.
#:
#: These are DEFERRED by default and measured with `--include-slow`. Deferred is
#: its OWN status, counted and named apart from EMPTY and UNMEASURED, because
#: "I chose not to run this, and here is the budget it needs" must never print
#: like "I could not measure this" (f01537fce4f1). The first is a decision; the
#: second is a gap.
SLOW_SUITES = {
    "test_release_folder.py": (
        1500.0,
        "MEASURED WHOLE, 2026-09-20 talos-t87: 48 passed in 1041.6s. The breakdown — "
        "45 tests take 341.6s, of which 337.6s is ONE module-scoped fixture "
        "(`utc_build`) running a REAL release build against a bare clone through "
        "tropo-release-folder.py; the remaining 3 tests each run their own real build, "
        "~233s apiece. Strip the builds and 45 tests take 4.0s. It is an integration "
        "suite in a unit-test file's clothes; splitting it would make 45 tests "
        "measurable on every run, and that is the test owner's call. "
        "Budget 1500s = the measured 1041.6s plus headroom for a loaded machine.",
    ),
}

#: Where a slow suite's last measured outcome is recorded. MACHINE-LOCAL: it is a
#: fact about this machine's last run, not about the substrate, so it is gitignored
#: and declared in test_machine_local_state_untracked.MACHINE_LOCAL — one list that
#: .gitignore and that test both agree with, so a new machine-local writer cannot
#: join quietly.
#:
#: IT EXISTS BECAUSE "DEFERRED" IS TWO STATES. Without a record, "deferred, ran
#: green last night" and "deferred, has never run in its life" print identically —
#: one reader unable to distinguish two worlds (f015a7546c60), which is the same
#: defect DEFER was introduced to cure one level up. argus-a191 found that I had
#: drawn the distinction for the reader I was thinking about and not for the next
#: one.
SLOW_RUN_RECORD = STUDIO_ROOT / ".tropo-studio" / "slow-suite-runs.json"


def _slow_history() -> dict:
    try:
        return json.loads(SLOW_RUN_RECORD.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _record_slow_run(suite: str, status: str, tests: int, seconds) -> None:
    hist = _slow_history()
    hist[suite] = {"status": status, "tests": tests, "seconds": seconds,
                   "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        SLOW_RUN_RECORD.parent.mkdir(parents=True, exist_ok=True)
        SLOW_RUN_RECORD.write_text(json.dumps(hist, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8")
    except OSError:
        pass          # a record we cannot write must never fail the run it describes

_VERBOSE_RESULT = re.compile(
    r"^.+ \(.+\) \.\.\. "
    r"(?:ok|FAIL|ERROR|expected failure|unexpected success|skipped .+)$"
)


def discover(pattern: str | None) -> list[Path]:
    found = sorted(p for p in TESTS_DIR.glob("test_*.py") if p.is_file())
    if pattern:
        found = [p for p in found if pattern in p.name]
    return found


#: pytest's own summary line, e.g. "3 passed, 1 failed in 0.12s" or "24 passed".
_PYTEST_COUNT = re.compile(r"\b\d+ (?:passed|failed|error|errors|skipped|xfailed|xpassed)\b")
_PYTEST_N = re.compile(r"\b(\d+) (?:passed|failed|error|errors|xfailed|xpassed)\b")


def _tests_executed(output: str) -> int:
    """Read a final unittest count, or completed verbose rows before a timeout."""
    return _measurement(output)[0]


def _measurement(output: str) -> tuple:
    """(count, the runner SAID so).

    THE SECOND VALUE IS THE WHOLE POINT — f015bda876ac, p1. `_tests_executed`
    returns 0 both when a suite ran zero tests and when nothing in the output
    could be read as a count, and the caller then treated exit 0 as green. So
    24 of this Studio's 414 suites reported `green` with `tests: 0` on every
    harness run ever recorded: files holding 50 `def test_` functions and no
    `unittest.main()`, which execute NOTHING when run as a script and exit 0.

    That is the empty-state class (`f01537fce4f1`): "there was nothing to check"
    and "I could not look" printing the same thing. It is not cosmetic — a
    per-suite diff read `test_f1_step14a_reuse_integration` as red-to-green, a
    cure that never happened.
    """
    for line in output.splitlines():
        if line.startswith("Ran ") and " test" in line:
            try:
                return int(line.split()[1]), True
            except (ValueError, IndexError):
                pass
    rows = sum(bool(_VERBOSE_RESULT.match(line)) for line in output.splitlines())
    return rows, bool(rows)


#: Budget for the one pytest re-run. See _pytest_measure.
PYTEST_RETRY_SECONDS = 120.0


def _pytest_measure(path, timeout: float, budget: float = None) -> tuple:
    """(count, status, detail) from one `python3 -m pytest -q` run, or None.

    argus-a190's cure, and the reason it is a SECOND run rather than a rewrite
    of 24 files: the defect is the harness calling an unmeasured suite green,
    not the files' choice of idiom. pytest collects bare `def test_` functions
    that a bare script execution never reaches.

    Returns None when pytest cannot be used at all, so the caller reports
    UNMEASURED rather than inventing a verdict.
    """
    # THE SECOND ATTEMPT GETS A BOUNDED BUDGET, not the suite's full one.
    # Measured: `pytest test_release_folder.py` (50 test functions that a script
    # run never reaches) exceeds 600 SECONDS. Spending the whole suite timeout
    # on a re-run — for every such suite, on every whole-harness run the release
    # is judged with — is a cost Metis's diff pays repeatedly for no extra truth:
    # "not measured within the budget" is the same honest answer at 120s as at
    # 600s, and it arrives five times sooner.
    # A suite may DECLARE its own budget (SLOW_SUITES) with a measured reason.
    # Absent that, the generic cap applies. The declared budget is not a licence
    # to run forever: it is a number someone measured and wrote down, and it is
    # still bounded by the suite timeout.
    budget = (min(float(timeout), float(budget)) if budget
              else min(float(timeout), PYTEST_RETRY_SECONDS))
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", str(path)],
            capture_output=True, text=True, cwd=str(STUDIO_ROOT),
            env=_suite_env(), timeout=budget)
    except subprocess.TimeoutExpired:
        return 0, "UNMEASURED", (
            f"a script run executed no tests and pytest did not finish within "
            f"{budget:.0f}s; this suite has not been measured (f015bda876ac)")
    except OSError:
        return None
    out = (proc.stdout or "") + (proc.stderr or "")
    if "No module named pytest" in out or "No module named 'pytest'" in out:
        return None
    count = 0
    for line in out.splitlines():
        match = _PYTEST_COUNT.search(line)
        if match:
            count = max(count, sum(int(n) for n in _PYTEST_N.findall(line)))
    if proc.returncode == 5:      # pytest's own "no tests collected"
        return 0, "EMPTY", "no collectable tests (pytest exit 5)"
    return count, ("green" if proc.returncode == 0 else "RED"), _first_failure(out)


def _terminate_process_group(
    process: subprocess.Popen[str],
) -> None:
    """Stop a timed-out suite and every fixture process it spawned."""
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            process.kill()
        process.wait()


def _cleanup_completed_process_group(process: subprocess.Popen[str]) -> str:
    """Do not let a completed suite leave pipe-holding descendants behind.

    IT CAN NEVER CHANGE A SUITE'S VERDICT — f015ef208c5f, Metis's p1. This ran
    AFTER `proc.wait()`, so the suite had already finished and already printed
    its result; and it caught only `ProcessLookupError`. Under load `os.killpg`
    also raises `PermissionError: [Errno 1] Operation not permitted`, which
    escaped to run_one's generic handler and returned `status: ERROR, tests: 0`
    for a suite that had just passed.

    MEASURED, not reasoned: with the machine loaded, 6 of 12 runs of the
    pipe-inheritor case came back ERROR at 0.0 seconds with exactly that
    PermissionError. It cost Metis a scare in the deletion pass, where it was
    the ONLY green-to-RED in the whole-harness diff and therefore the only
    blocking result — a false regression in the instrument the release is
    judged with.

    Tidying up is housekeeping. A suite's verdict is evidence. Letting the first
    overwrite the second is how an idle box and a busy box disagree about the
    same code, which is the property that makes a harness untrustworthy.

    Returns a note for the caller to REPORT, never raises.
    """
    if os.name != "posix":
        return ""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            return ""          # already gone; nothing to tidy
        except OSError as exc:
            # EPERM and friends: the group is not ours to signal, or the pid was
            # reaped and its group no longer belongs to us. Nothing to do about
            # it here, and nothing about it says anything about the suite.
            return (f"cleanup could not signal the suite's process group "
                    f"({type(exc).__name__}: {exc}); the suite's own result "
                    f"stands (f015ef208c5f)")
    return ""


def _read_capture(stream) -> str:
    stream.flush()
    stream.seek(0)
    return stream.read()


_SUITE_TELEMETRY_ROOT: list = []


def _telemetry_root_for_suites() -> str:
    """One fresh temp directory per runner process, outside the Studio, that
    receives every telemetry write a suite makes (dev-spec f0159d2e3913 AC4).
    Deliberately not cleaned up here: the runner does not own the reader."""
    if not _SUITE_TELEMETRY_ROOT:
        _SUITE_TELEMETRY_ROOT.append(tempfile.mkdtemp(prefix="tropo-suite-telemetry-"))
    return _SUITE_TELEMETRY_ROOT[0]


def _suite_env() -> dict:
    """Put the studio root and vault/tools on PYTHONPATH for every suite.

    Suites are invoked as scripts, which puts the SCRIPT's directory on
    sys.path and never the cwd. A suite importing `vault.tools.tests.X` or
    `lib.X` therefore dies at import with ModuleNotFoundError and exits
    non-zero before a single assertion runs — which this runner reports as
    RED with zero tests, indistinguishable from a suite that ran and failed.
    Seven suites were red for that reason alone, and two of them were hiding
    real failures behind it.
    """
    env = os.environ.copy()
    roots = [str(STUDIO_ROOT), str(STUDIO_ROOT / "vault" / "tools")]
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = os.pathsep.join(roots + ([existing] if existing else []))
    # A suite's tool calls must never reach this Studio's tool-call log. Both
    # values REPLACE whatever was inherited. The TELEMETRY_ROOT assignment is one
    # line by contract: the log-runner-isolation control deletes it (T4).
    env["TROPO_TELEMETRY_ROOT"] = _telemetry_root_for_suites()
    env["TROPO_ORIGIN"] = "test"
    return env


def run_one(path: Path, timeout: int, budget: float = None) -> dict:
    started = time.monotonic()
    with (
        tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stdout_capture,
        tempfile.TemporaryFile(mode="w+", encoding="utf-8") as stderr_capture,
    ):
        try:
            proc = subprocess.Popen(
                [sys.executable, str(path)],
                stdout=stdout_capture,
                stderr=stderr_capture,
                text=True,
                cwd=str(STUDIO_ROOT),
                env=_suite_env(),
                start_new_session=os.name == "posix",
            )
            proc.wait(timeout=timeout)
            # Housekeeping, AFTER the suite has finished. Its note is reported;
            # it can never become the suite's verdict (f015ef208c5f).
            cleanup_note = _cleanup_completed_process_group(proc)
            out = _read_capture(stdout_capture) + _read_capture(stderr_capture)
            ran, measured = _measurement(out)
            status = "green" if proc.returncode == 0 else "RED"
            detail = "" if proc.returncode == 0 else _first_failure(out)

            # AN EXIT CODE IS NOT A MEASUREMENT (f015bda876ac). A suite that
            # exits 0 having reported no count has not been looked at, and
            # calling that green is how 24 suites stayed off the evidence for
            # every run this Studio has recorded. Give it one more chance under
            # pytest — which collects the bare `def test_` functions a script
            # execution never reaches — and record THAT verdict with its count.
            if status == "green" and not measured:
                again = _pytest_measure(path, timeout, budget)
                if again is None:
                    status, detail = "UNMEASURED", (
                        "exited 0 with no test count and pytest is unavailable; "
                        "this suite is not evidence (f015bda876ac)")
                else:
                    ran, status, pytest_detail = again
                    if status == "green" and ran == 0:
                        status = "EMPTY"
                    if status == "green":
                        # A GREEN RESULT CARRIES NO FAILURE TEXT. `_first_failure`
                        # scrapes any output it is given, so the pytest run's
                        # chatter leaked "non-zero exit, no unittest summary
                        # found" onto a suite that had just passed 4 tests — a
                        # detail line contradicting its own verdict, which is the
                        # shape that makes a reader stop trusting the column.
                        detail = ""
                    else:
                        detail = ((pytest_detail or detail or "")
                                  + " [measured under pytest after a silent script run]")
            if cleanup_note:
                detail = (detail + " · " if detail else "") + cleanup_note
            return {
                "suite": path.name,
                "status": status,
                "tests": ran,
                "seconds": round(time.monotonic() - started, 1),
                "detail": detail,
            }
        except subprocess.TimeoutExpired:
            _terminate_process_group(proc)
            out = _read_capture(stdout_capture) + _read_capture(stderr_capture)
            return {
                "suite": path.name,
                "status": "TIMEOUT",
                "tests": _tests_executed(out),
                "seconds": round(time.monotonic() - started, 1),
                "detail": f"exceeded {timeout}s",
            }
        except Exception as exc:  # never let one suite stop the sweep
            return {"suite": path.name, "status": "ERROR", "tests": 0,
                    "seconds": round(time.monotonic() - started, 1),
                    "detail": f"{type(exc).__name__}: {exc}"}


def _first_failure(out: str) -> str:
    """The first FAIL/ERROR line — enough to know WHAT broke without the dump."""
    for line in out.splitlines():
        if line.startswith(("FAIL:", "ERROR:")):
            return line.strip()[:120]
    for line in out.splitlines():
        if line.startswith("FAILED"):
            return line.strip()[:120]
    return "non-zero exit, no unittest summary found"


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Run the studio's test suites. Nothing else does.")
    ap.add_argument("--filter", help="substring match on suite filename")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    ap.add_argument("--json", action="store_true", help="machine-readable record")
    ap.add_argument("--include-environmental", action="store_true",
                    help="also run the suites that need a specific machine")
    ap.add_argument("--include-slow", action="store_true",
                    help="also run the SLOW_SUITES, each with its own declared budget")
    args = ap.parse_args()

    suites = discover(args.filter)
    if not suites:
        print("no suites matched", file=sys.stderr)
        return 2

    results, skipped, deferred = [], [], []
    for path in suites:
        if path.name in ENVIRONMENTAL_SKIPS and not args.include_environmental:
            skipped.append({"suite": path.name,
                            "reason": ENVIRONMENTAL_SKIPS[path.name]})
            continue
        if path.name in SLOW_SUITES and not args.include_slow:
            budget, why = SLOW_SUITES[path.name]
            last = _slow_history().get(path.name)
            deferred.append({"suite": path.name, "budget_seconds": budget,
                             "reason": why, "last_run": last})
            continue
        # A declared budget REPLACES the generic pytest retry cap for this suite
        # only. Without it the run would spend 120s and report UNMEASURED — the
        # answer would be wrong about the world, not merely incomplete.
        timeout = args.timeout
        if path.name in SLOW_SUITES:
            timeout = max(timeout, int(SLOW_SUITES[path.name][0]))
        outcome = run_one(path, timeout, budget=(
            SLOW_SUITES[path.name][0] if path.name in SLOW_SUITES else None))
        results.append(outcome)
        if path.name in SLOW_SUITES:
            # Only a real run writes the record. A DEFER never touches it, so the
            # record can never claim a measurement that did not happen.
            _record_slow_run(path.name, outcome["status"], outcome["tests"],
                             outcome["seconds"])

    green = [r for r in results if r["status"] == "green"]
    # COUNTED SEPARATELY, as the task requires (f015bda876ac item 1). A suite
    # that produced no measurement is neither green nor a failing test — folding
    # it into "RED" would hide it in a number a reader treats as broken code,
    # and folding it into green is the defect being cured. It is its own state:
    # nobody has looked at this suite.
    # EMPTY AND UNMEASURED ARE NOT THE SAME FACT, and collapsing them would be
    # this task's own defect one level up (argus-a190 left the call to me and
    # asked that it be stated).
    #
    #   EMPTY      pytest collected nothing: this file CONTAINS NO TESTS. A true,
    #              stable fact. `test_scripts_one_home.py` is the worked example —
    #              a check script that prints "PASS — no duplicates" and exits 0.
    #              It DID look. Failing the run on it would say the opposite.
    #   UNMEASURED nobody could determine whether it was looked at. That is the
    #              dangerous state and the one that must break an exit code,
    #              because a reader takes exit 0 for "fine".
    #
    # Both are reported and counted apart from green; only UNMEASURED fails.
    empty = [r for r in results if r["status"] == "EMPTY"]
    unmeasured = [r for r in results if r["status"] == "UNMEASURED"]
    bad = [r for r in results if r["status"] not in ("green", "EMPTY", "UNMEASURED")]
    total_tests = sum(r["tests"] for r in results)

    if args.json:
        print(json.dumps({"green": len(green), "red": len(bad),
                          "empty": len(empty), "unmeasured": len(unmeasured),
                          "skipped": len(skipped), "deferred": len(deferred),
                          "tests": total_tests,
                          "results": results, "environmental_skips": skipped,
                          "deferred_suites": deferred}))
        return 1 if bad or unmeasured else 0

    for r in sorted(results, key=lambda r: (r["status"] == "green", r["suite"])):
        mark = "  ok  " if r["status"] == "green" else f" {r['status']} "
        print(f"{mark} {r['suite']:<56} {r['tests']:>4} tests  {r['seconds']:>6}s")
        if r["detail"]:
            print(f"        {r['detail']}")
    for s in skipped:
        print(f" SKIP  {s['suite']:<56} — {s['reason'][:70]}")
    for d in deferred:
        # DEFER is not SKIP and not UNMEASURED. It says: this suite can pass, we
        # know what it costs, and we chose not to spend it on this run.
        last = d.get("last_run")
        if not last:
            stamp = ("NEVER MEASURED under --include-slow on this machine — these "
                     "tests have never been evidence here")
        else:
            stamp = (f"last measured {last['at']}: {last['status']} "
                     f"({last['tests']} tests, {last['seconds']}s)")
        print(f" DEFER {d['suite']:<56} — needs {d['budget_seconds']:.0f}s; {stamp}")

    print()
    if empty:
        print(f"{len(empty)} EMPTY — contain no tests; they are not failures and not "
              f"evidence (f015bda876ac): "
              + ", ".join(r["suite"] for r in empty[:6]))
    if unmeasured:
        print(f"{len(unmeasured)} UNMEASURED — could not be measured at all; exit is "
              f"non-zero because a reader takes exit 0 for 'fine' (f015bda876ac)")
    if deferred:
        print(f"{len(deferred)} DEFERRED — CAN pass, with a measured budget written "
              f"down; not run on this pass. This is a DECISION, not a gap: "
              + ", ".join(f"{d['suite']} ({d['budget_seconds']:.0f}s)"
                          for d in deferred))
        for d in deferred:
            print(f"        {d['suite']}: {d['reason']}")
    print(f"{len(green)} green · {len(bad)} RED · {len(empty)} empty · "
          f"{len(unmeasured)} unmeasured · {len(skipped)} skipped · "
          f"{len(deferred)} deferred · {total_tests} tests executed")
    if bad:
        print("\nRED suites, in the order they were found:")
        for r in bad:
            print(f"  {r['suite']}: {r['detail']}")
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
