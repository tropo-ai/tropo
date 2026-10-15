#!/usr/bin/env python3
"""v1.101 declared acceptance controls for dev-specs f0159d2e3913 (tool-call log) and
f015188cef9c (suite evidence in the release folder). Argus A195, 2026-09-25.

Shape (A194's and Metis G146's): positive -> one named fault -> restore -> positive.
Run ONLY in a clean, DETACHED disposable checkout (tropo-verify's worktree, or a
private clone at a detached commit). Returns the fault run's real failing exit status,
so tropo-verify reads `control_expect: fail` from the bytes. Exit 126 means the control
could not be established: the positive failed, the fault could not be placed exactly
once, the fault run passed, or the restore did not return to green. A 126 is never
evidence of anything.

Every fault keys on a symbol the two specs fix in their "Control anchors" section. A
builder who renames one gets a 126 here, which is the signal to restore the anchor, not
to edit this file. This file is outside the runner's `test_*.py` glob on purpose: it is
an instrument, not a suite.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

_LOG = "vault/tools/tests/test_tool_run_telemetry.py"
_SUI = "vault/tools/tests/test_suite_evidence_folder.py"
_TL = "vault/tools/lib/tool_log.py"
_TR = "vault/tools/lib/tool_run.py"
_SC = "vault/tools/lib/suite_capture.py"
_AF = "vault/tools/lib/accepted_failures.py"   # f0153453e447: the one matcher, where the baseline lookup was
_RF = "vault/tools/tropo-release-folder.py"
_PR = "vault/tools/tropo-publish-release.py"
_DC = "vault/tools/tests/studio_debt_classes.py"
_S0A = "vault/tools/tests/test_post_migration_release_clean.py"
_VAL = "vault/tools/tests/test_validator_debt_split.py"

CASES = {
    # f0159d2e3913, tool-call log: each case breaks ONE contract-fixed mechanism.
    "log-append": {"file": _TL, "test": [_LOG, "T1BeginEnd"]},
    "log-inert": {"file": _TL, "test": [_LOG, "T6InertRecorder"]},
    "log-parent-env": {"file": _TR, "test": [_LOG, "T3Nesting"]},
    "log-runner-isolation": {"file": "vault/tools/tropo-run-suites.py",
                             "test": [_LOG, "T4TestIsolation"]},
    "log-key-screen": {"file": _TL, "test": [_LOG, "T5BodyFree"]},
    "log-coverage-unwrap": {"file": "vault/tools/tropo-boot-run.py", "test": [_LOG, "T7Coverage"]},
    "log-session-line": {"file": "vault/tools/tropo-compact-continue.py",
                         "test": [_LOG, "T9ReadTimeAttribution"]},
    "log-bare-exit": {"file": _TR, "test": [_LOG, "T10ExitSemantics"]},
    "log-dedupe": {"file": _TL, "test": [_LOG, "T11ReaderRobustness"]},
    "log-commit-carry": {"file": "vault/tools/tropo-commit.py", "test": [_LOG, "T12TwoClone"]},
    "log-state-rule": {"file": "vault/tools/lib/package_state_exclusions.py",
                       "test": [_LOG, "T13NeverShips"]},
    "log-expected-sources": {"file": "vault/tools/tropo-drain-tool-telemetry.py",
                             "test": [_LOG, "T14ExpectedSources"]},
    # f015188cef9c, suite evidence: each case breaks ONE contract-fixed mechanism.
    "suite-one-classifier": {"file": _PR, "test": [_SUI, "S1OneClassifier"]},
    "suite-json-rederive": {"file": _SC, "test": [_SUI, "S1OneClassifier"]},
    "suite-per-identity": {"file": _AF, "test": [_SUI, "S2FailureIdentity"]},   # re-pointed by f0153453e447
    "suite-synthetic-identity": {"file": _SC, "test": [_SUI, "S3NothingFallsThrough"]},
    "suite-write-split": {"file": _SC, "test": [_SUI, "S4WritesDuringRun"]},
    "suite-shallow-check": {"file": _SC, "test": [_SUI, "S5PreparedRoot"]},
    "suite-probe-state": {"file": _SC, "test": [_SUI, "S6ProbesRecorded"]},
    "suite-default-caller": {"file": _RF, "test": [_SUI, "S7FolderAndCaller"]},
    "suite-folder-outputs": {"file": _RF, "test": [_SUI, "S7FolderAndCaller"]},
    "suite-reason-prompt": {"file": _PR, "test": [_SUI, "S8ReasonNotRefusal"]},
    "suite-fixture-optout": {"file": "vault/tools/tests/test_release_folder.py",
                             "test": [_SUI, "S9NoRecursion"]},
    "suite-nested-guard": {"file": _SC, "test": [_SUI, "S9NoRecursion"]},
    # f0152564d217, validator debt split (redesigned on the existing ratchet after skeptic 188).
    "val-live-classes": {"file": _DC, "test": [_VAL, "V1DurableStable"]},
    "val-full-flag": {"file": "vault/tools/tropo-validate.py", "test": [_VAL, "V2FullLists"]},
    "val-declared-totals": {"file": _DC, "test": [_VAL, "V3DeclaredTotals"]},
    "val-crash-record": {"file": _S0A, "test": [_VAL, "V4HidingIsNotProgress"]},
    "val-misclassify": {"file": _DC, "test": [_VAL, "V4HidingIsNotProgress"]},
    "val-durable-verdict": {"file": _S0A, "test": [_VAL, "V5GateOnDurable"]},
    "val-identity-delta": {"file": _DC, "test": [_VAL, "V8IdentityReplacement"]},
    "val-gating-live": {"file": _S0A, "test": [_VAL, "V5GateOnDurable"]},
}


class Unestablished(Exception):
    pass


def require(cond, msg):
    if not cond:
        raise Unestablished(msg)


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "-C", str(root), *args], env=env,
                          capture_output=True, text=True, check=True).stdout


def guard(root):
    require(Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() == root,
            "root must be the checkout root")
    require(git(root, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD",
            "REFUSED: a branch checkout; use a detached disposable checkout")
    require(not git(root, "status", "--porcelain=v1", "--untracked-files=no").strip(),
            "REFUSED: tracked checkout is not clean")


def _func_node(text, name):
    import ast
    hits = [n for n in ast.walk(ast.parse(text))
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    require(len(hits) == 1, f"expected exactly one def {name}, found {len(hits)}")
    return hits[0]


def _func_src(text, name):
    node = _func_node(text, name)
    lines = text.splitlines(keepends=True)
    return "".join(lines[node.lineno - 1:node.end_lineno])


def _neuter(text, name, stmt):
    """Insert `stmt` as the first statement of def `name`, after any docstring."""
    import ast
    node = _func_node(text, name)
    first = node.body[0]
    if (isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant)
            and isinstance(first.value.value, str) and len(node.body) > 1):
        first = node.body[1]
    lines = text.splitlines(keepends=True)
    line = lines[first.lineno - 1]
    indent = line[:len(line) - len(line.lstrip())]
    lines.insert(first.lineno - 1, f"{indent}{stmt}\n")
    return "".join(lines)


def _drop_line(text, needle):
    lines = text.splitlines(keepends=True)
    hits = [i for i, l in enumerate(lines) if needle in l]
    require(len(hits) == 1, f"expected exactly one line containing {needle!r}, found {len(hits)}")
    del lines[hits[0]]
    return "".join(lines)


def _swap_call(text, callee, stub):
    """Replace the single call site `callee(` with `stub(`, leaving its arguments."""
    require(text.count(callee + "(") == 1, f"expected exactly one call to {callee}(")
    return text.replace(callee + "(", stub + "(", 1)


def fault(case, text):
    # ---- f0159d2e3913 ----
    if case == "log-append":
        return _neuter(text, "_append", "return None")
    if case == "log-inert":
        # Inertness may be defended in depth (A194's lesson at b3ad23a42): narrow the
        # required layer and any wrapper layer present, so the property is tested.
        fn = _func_src(text, "_append")
        require(fn.count("except Exception:") == 1, "expected exactly one `except Exception:` in _append")
        return text.replace(fn, fn.replace("except Exception:", "except ZeroDivisionError:", 1), 1)
    if case == "log-parent-env":
        return _drop_line(text, 'os.environ["TROPO_TOOL_PARENT"] =')
    if case == "log-runner-isolation":
        return _drop_line(text, '"TROPO_TELEMETRY_ROOT"')
    if case == "log-key-screen":
        return _neuter(text, "_screen", "return fields")
    if case == "log-coverage-unwrap":
        require(text.count("tool_run.run(main, __file__)") == 1, "expected one wrapped guard in tropo-boot-run.py")
        return text.replace("tool_run.run(main, __file__)", "main()", 1)
    if case == "log-session-line":
        return _swap_call(text, "tool_log.write_session", "(lambda *a, **k: None)")
    if case == "log-bare-exit":
        line = "return None  # bare-main: exit semantics preserved (T10)"
        require(text.count(line) == 1, "expected the contract's run_bare() final line exactly once")
        return text.replace(line, "raise SystemExit(result)", 1)
    if case == "log-dedupe":
        return _neuter(text, "_dedupe", "return list(lines)")
    if case == "log-commit-carry":
        return _swap_call(text, "tool_log.carry_paths", "(lambda *a, **k: ([], []))")
    if case == "log-state-rule":
        return _drop_line(text, '".tropo-studio/tool-log/"')
    if case == "log-expected-sources":
        # Metis event 678: the existing --expect-host is the population, no registry.
        # Emptying it at the top of report() makes an expected machine vanish.
        return _neuter(text, "report", "expect_hosts = ()")
    # ---- f015188cef9c ----
    if case == "suite-one-classifier":
        return _swap_call(text, "suite_capture.render_line", "(lambda r, *a, **k: 'suites: ' + str(r.state))")
    if case == "suite-json-rederive":
        return _neuter(text, "_json_matches_archive", "return True")
    if case == "suite-per-identity":
        # Per SUITE, not per identity: any listed identity in a suite makes every red identity in that
        # suite read accepted. Re-pointed at f0153453e447: the baseline lookup this once neutered
        # (_baseline_failed) is gone, and the one matcher is accepted_failures.is_accepted.
        return _neuter(text, "is_accepted",
                       'return any(k.split("::", 1)[0] == key.split("::", 1)[0] for k, _ in index)')
    if case == "suite-synthetic-identity":
        return _neuter(text, "_synthetic_identity", "return None")
    if case == "suite-write-split":
        require(text.count('"--ignored"') == 1, 'expected exactly one "--ignored" token')
        return re.sub(r'"--ignored",\s*', "", text, count=1)
    if case == "suite-shallow-check":
        return _neuter(text, "_require_full_history", "return None")
    if case == "suite-probe-state":
        return _neuter(text, "_probe_failures", "return []")
    if case == "suite-default-caller":
        return _swap_call(text, "suite_capture.capture", "(lambda *a, **k: None)")
    if case == "suite-folder-outputs":
        pat = re.compile(r'^(FOLDER_OUTPUTS\s*=\s*\(.*?)(,\s*"suite-evidence\.json")(,\s*"suite-evidence\.tar")', re.M | re.S)
        require(len(pat.findall(text)) == 1, "expected FOLDER_OUTPUTS to end with the two evidence names")
        return pat.sub(r"\1", text, count=1)
    if case == "suite-reason-prompt":
        return _neuter(text, "_suite_reason_needed", "return False")
    if case == "suite-fixture-optout":
        needle = '"--no-suite-evidence", "--reason", "fixture"'
        require(text.count(needle) == 1, f"expected exactly one {needle}")
        return re.sub(re.escape(needle) + r",?\s*", "", text, count=1)
    if case == "suite-nested-guard":
        return _neuter(text, "_nested_capture_active", "return None")
    # ---- f0152564d217 ----
    if case in ("val-live-classes", "val-declared-totals"):
        name = "LIVE_CLASSES" if case == "val-live-classes" else "DECLARED_TOTALS"
        pat = re.compile(r"^" + name + r"\s*(:[^=\n]*)?=", re.M)
        require(len(pat.findall(text)) == 1, f"expected exactly one top-level {name} assignment")
        # Keep the original bound to a throwaway name, then empty the real one.
        return pat.sub(f"_CONTROL_ORIGINAL_{name} =", text, count=1) + f"\n{name} = {{}}\n"
    if case == "val-misclassify":
        require(len(re.findall(r"^LIVE_CLASSES\s*(:[^=\n]*)?=", text, re.M)) == 1,
                "expected exactly one top-level LIVE_CLASSES assignment")
        return text + '\nLIVE_CLASSES["UID Consistency"] = "control: a known durable class marked live"\n'
    if case == "val-full-flag":
        return _neuter(text, "_cap", "return items[:n]")
    if case == "val-crash-record":
        return _neuter(text, "_measurement_incomplete", "return []")
    if case == "val-gating-live":
        # _gates() stops excluding live/clock classes: a curated live class gates again.
        return _neuter(text, "_gates", "return name in gating if curated else name not in excused")
    if case == "val-identity-delta":
        # Counts only: a same-count replacement then reads as unchanged.
        return _neuter(text, "durable_delta",
                       "return {k: ([], []) for k in set(baseline_findings) | set(current_findings)}")
    if case == "val-durable-verdict":
        return _neuter(text, "_durable_for_verdict", "return failed")
    raise Unestablished(f"unknown case {case}")


def run_tests(root, spec):
    """(rc, executed, tail). Skipped tests are NOT executed tests (sa.skeptic 179)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PYTHONPATH"] = ".:vault/tools"
    test = spec["test"]
    require((root / test[0]).is_file(), f"test file {test[0]} does not exist at this commit")
    p = subprocess.run([sys.executable, "-B", test[0], "-v", *test[1:]], cwd=root,
                       env=env, capture_output=True, text=True, timeout=1800)
    ran = re.findall(r"^Ran (\d+) tests?", p.stderr, re.M)
    n = int(ran[-1]) if ran else 0
    skipped = re.findall(r"skipped=(\d+)", p.stderr.splitlines()[-1] if p.stderr.strip() else "")
    n -= int(skipped[-1]) if skipped else 0
    return p.returncode, n, p.stderr[-1500:]


def commit_fault(root, rel):
    """Commit the fault on the detached HEAD: fixtures that build from `git archive HEAD`
    would not see an uncommitted edit."""
    git(root, "add", "--", rel)
    git(root, "-c", "user.name=a195-control", "-c", "user.email=control@invalid",
        "commit", "-q", "--no-verify", "-m", "A195 control fault (disposable)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case", choices=sorted(CASES))
    ap.add_argument("--root", default=".")
    args = ap.parse_args()
    root = Path(args.root).resolve()
    spec = CASES[args.case]
    path = root / spec["file"]
    try:
        guard(root)
        require(path.is_file(), f"anchor file {spec['file']} does not exist at this commit")
        head = git(root, "rev-parse", "HEAD").strip()
        original = path.read_bytes()
        rc, n, _ = run_tests(root, spec)
        require(rc == 0 and n > 0, f"positive not green (rc={rc}, executed={n})")
        faulted = fault(args.case, original.decode("utf-8"))
        if spec["file"].endswith(".py"):
            try:
                compile(faulted, spec["file"], "exec")
            except SyntaxError as exc:
                raise Unestablished(f"fault is a syntax break, not the named fault: {exc}")
        path.write_bytes(faulted.encode("utf-8"))
        try:
            commit_fault(root, spec["file"])
            frc, fn, tail = run_tests(root, spec)
        finally:
            git(root, "reset", "-q", "--hard", head)
        require(fn > 0, "fault run executed zero tests")
        require(frc != 0, "fault run PASSED: the named test does not detect this fault")
        rc2, n2, _ = run_tests(root, spec)
        require(rc2 == 0 and n2 > 0, f"restore did not return green (rc={rc2})")
        require(path.read_bytes() == original, "restore did not restore exact bytes")
        print(f"[CONTROL] {args.case}: positive ran {n} ok; fault ran {fn} rc={frc}; restored ran {n2} ok")
        print(tail, file=sys.stderr)
        return frc
    except Unestablished as exc:
        print(f"[UNESTABLISHED] {args.case}: {exc}", file=sys.stderr)
        return 126


if __name__ == "__main__":
    sys.exit(main())
