"""suite_capture — full-suite evidence for a release folder (dev-spec f015188cef9c).

The normal preparation path captures the full suite ONCE, for the exact commit being
released, in a fresh prepared clone; ONE classifier reads the retained archive; ONE
renderer prints the line that `--verify` and the publisher both show.

WHAT IS PROMOTED, NOT REWRITTEN. Two pieces come verbatim in logic from Metis G146's
workspace (agents/metis/.tropo-capsule/workspace/g146/), where they ran the v1.100.1
capture by hand:
  * the OBSERVER (her suite-capture/capture.py): it imports the committed runner and
    watches its existing seams -- run_one, _read_capture and the module-local
    subprocess -- so every attempt's stdout/stderr, command and return code is
    retained. The runner still owns discovery, iteration, timeouts and verdicts;
    nothing here parses a verdict or loops over suites a second time;
  * the FAILURE EXTRACTOR (her suite-comparison.py failure_labels): the unittest and
    pytest label parser.
What is new is the method-level normalization the classifier compares on, and the
capture, classifier and renderer below.

The runner, tropo-run-suites.py, is not changed by this module and must not be.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from lib import tool_log  # absolute: the publisher loads this file standalone, by path

TEST_HOME = "vault/tools/tests/"


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# The observer (promoted from Metis G146, suite-capture/capture.py)
# ---------------------------------------------------------------------------

def load_runner(path):
    spec = importlib.util.spec_from_file_location("observed_suite_runner", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Observer:
    """Retains every attempt the runner makes. Output folders must be new, so a
    previous run cannot silently be overwritten."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=False)
        self.files, self.errors, self.attempts, self.outcomes = {}, [], [], []
        self.current = None
        self.streams = {}

    def save(self, name, value):
        try:
            data = value if isinstance(value, bytes) else value.encode("utf-8")
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            self.files[name] = {"sha256": digest(data), "bytes": len(data)}
            return name
        except Exception as exc:
            self.errors.append(f"{name}: {type(exc).__name__}: {exc}")
            return None

    def attempt(self, kind, command, timeout):
        row = {"suite": self.current, "kind": kind, "command": list(map(str, command)),
               "timeout": timeout, "stdout": None, "stderr": None, "returncode": None}
        self.attempts.append(row)
        row["id"] = len(self.attempts)
        return row

    def output(self, row, channel, value):
        if value is None:
            value = ""
        if isinstance(value, bytes):
            # TimeoutExpired can carry bytes despite subprocess.run(text=True).
            value = value.decode("utf-8", errors="replace")
            row["timeout_bytes_decoding"] = "utf-8 with replacement"
        row[channel] = self.save(f"attempts/{row['id']:05d}-{channel}.txt", value)

    def observe(self, runner):
        original_one, original_read = runner.run_one, runner._read_capture
        original_subprocess = runner.subprocess

        def popen(command, **kwargs):
            row = self.attempt("script", command, None)
            for channel in ("stdout", "stderr"):
                self.streams[id(kwargs[channel])] = (row, channel)
            try:
                process = original_subprocess.Popen(command, **kwargs)
            except Exception as exc:
                row["exception"] = f"{type(exc).__name__}: {exc}"
                raise
            row["process"] = process
            return process

        def read(stream):
            row, channel = self.streams[id(stream)]
            try:
                value = original_read(stream)
            except Exception as exc:
                self.errors.append(f"attempt {row['id']} {channel}: {type(exc).__name__}: {exc}")
                raise
            self.output(row, channel, value)
            return value

        def run(command, **kwargs):
            row = self.attempt("pytest", command, kwargs.get("timeout"))
            try:
                result = original_subprocess.run(command, **kwargs)
            except original_subprocess.TimeoutExpired as exc:
                row["exception"] = "TimeoutExpired"
                self.output(row, "stdout", exc.stdout)
                self.output(row, "stderr", exc.stderr)
                raise
            except Exception as exc:
                row["exception"] = f"{type(exc).__name__}: {exc}"
                raise
            self.output(row, "stdout", result.stdout)
            self.output(row, "stderr", result.stderr)
            row["returncode"] = result.returncode
            return result

        def one(path, timeout, budget=None):
            self.current = path.name
            start = len(self.attempts)
            try:
                result = original_one(path, timeout, budget)
                self.outcomes.append(result)
                return result
            finally:
                for row in self.attempts[start:]:
                    process = row.pop("process", None)
                    if process is not None:
                        row["returncode"] = process.returncode
                        row["timeout"] = timeout
                    for channel in ("stdout", "stderr"):
                        if row[channel] is None:
                            self.errors.append(f"attempt {row['id']}: no retained {channel}")
                self.current = None

        # A module-local proxy: never replace functions on the shared subprocess module.
        runner.subprocess = SimpleNamespace(**{
            name: getattr(original_subprocess, name) for name in dir(original_subprocess)
        })
        runner.subprocess.Popen, runner.subprocess.run = popen, run
        runner._read_capture, runner.run_one = read, one


def observe_runner(runner_path, folder, options, tests_dir=None, configure=None) -> dict:
    """Run the committed runner's main() with `options`, observed. Returns the manifest.

    Metis's `capture()`, renamed only because `capture` is this module's release entry
    point. It refuses a runner whose bytes differ from the committed path.
    """
    runner_path = Path(runner_path).resolve()
    runner = load_runner(runner_path)
    root = runner.STUDIO_ROOT
    commit = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    relative = runner_path.relative_to(root).as_posix()
    committed = subprocess.check_output(["git", "-C", str(root), "show", f"{commit}:{relative}"])
    if committed != runner_path.read_bytes():
        raise ValueError("runner differs from the named committed source")
    observer = Observer(folder)
    observer.save("runner-source.py", committed)
    observer.save("capture-source.py", Path(__file__).read_bytes())
    if tests_dir is not None:
        runner.TESTS_DIR = Path(tests_dir).resolve()
    # Controls only; nothing outside the tests passes a fault injector.
    if configure:
        configure(runner, observer)
    observer.observe(runner)
    stdout, stderr = io.StringIO(), io.StringIO()
    argv = sys.argv
    try:
        sys.argv = [str(runner_path), *options]
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = runner.main()
    except BaseException as exc:
        observer.errors.append(f"runner interrupted: {type(exc).__name__}: {exc}")
        code = None
    finally:
        sys.argv = argv
    observer.save("runner-stdout.txt", stdout.getvalue())
    observer.save("runner-stderr.txt", stderr.getvalue())
    observer.save("results.json", json.dumps(observer.outcomes, indent=2) + "\n")
    complete = bool(observer.outcomes and observer.attempts and code is not None and not observer.errors)
    manifest = {"schema": 1, "source_commit": commit, "runner_path": str(runner_path),
                "runner_sha256": digest(committed), "command": [sys.executable, str(runner_path), *options],
                "tests_dir_override": str(runner.TESTS_DIR) if tests_dir is not None else None,
                "runner_exit_code": code, "capture_complete": complete,
                "limitation": "Runner-visible decoded text, re-encoded UTF-8; not original pipe bytes. "
                              "TimeoutExpired bytes use UTF-8 replacement. No environment dump. "
                              "Hashes detect alteration, not authenticity against manifest replacement.",
                "attempts": observer.attempts, "errors": observer.errors, "files": observer.files}
    data = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    # Failure to retain the manifest is an explicit capture failure, never evidence success.
    (observer.folder / "manifest.json").write_bytes(data)
    (observer.folder / "manifest.sha256").write_text(digest(data) + "\n", encoding="ascii")
    return manifest


def verify_archive(folder) -> list:
    """Errors in an observed archive; empty means intact and complete (Metis's verify)."""
    folder = Path(folder)
    errors = []
    try:
        data = (folder / "manifest.json").read_bytes()
        if digest(data) != (folder / "manifest.sha256").read_text().strip():
            errors.append("manifest hash mismatch")
        manifest = json.loads(data)
        if not manifest["capture_complete"] or manifest["errors"]:
            errors.append("capture declared incomplete")
        required = {"runner-source.py", "capture-source.py", "runner-stdout.txt", "runner-stderr.txt", "results.json"}
        attempts = manifest["attempts"]
        if not attempts:
            errors.append("no captured attempts")
        for row in attempts:
            for channel in ("stdout", "stderr"):
                if not row.get(channel):
                    errors.append(f"attempt {row['id']} missing {channel}")
                else:
                    required.add(row[channel])
        for name in required | set(manifest["files"]):
            path = folder / name
            if not path.resolve().is_relative_to(folder.resolve()):
                errors.append(f"path escapes archive: {name}")
                continue
            expected = manifest["files"].get(name)
            if expected is None or not path.is_file():
                errors.append(f"missing required file: {name}")
                continue
            payload = path.read_bytes()
            if len(payload) != expected["bytes"] or digest(payload) != expected["sha256"]:
                errors.append(f"output hash/size mismatch: {name}")
        results = json.loads((folder / "results.json").read_text())
        if not results or {r["suite"] for r in results} != {r["suite"] for r in attempts}:
            errors.append("results/attempt coverage mismatch or empty results")
        if manifest["runner_sha256"] != digest((folder / "runner-source.py").read_bytes()):
            errors.append("runner source hash mismatch")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        errors.append(f"invalid archive: {type(exc).__name__}: {exc}")
    return errors


# ---------------------------------------------------------------------------
# The failure extractor (promoted from Metis G146, suite-comparison.py)
# ---------------------------------------------------------------------------

def pytest_identity(label):
    # Only remove an optional checkout prefix before the known suite home.
    index = label.find(TEST_HOME)
    return label[index:] if index >= 0 else label


def failure_labels(text):
    labels = []
    for lineno, line in enumerate(text.splitlines(), 1):
        match = re.match(r"^(FAIL|ERROR|UNEXPECTED SUCCESS): (.+)$", line)
        if match:
            labels.append({"framework": "unittest", "raw_label": match[2], "identity": match[2],
                           "raw_line": line, "line": lineno})
            continue
        match = re.match(r"^(FAILED|ERROR) (.+)$", line)
        if match and ".py" in match[2]:
            # Pytest appends ' - exception detail' to summary nodeids. Do not
            # split a separator inside a parameter bracket; preserve subcases.
            raw = match[2]
            depth, stop = 0, len(raw)
            for index, char in enumerate(raw):
                if char == "[":
                    depth += 1
                elif char == "]":
                    depth -= 1
                if depth == 0 and raw[index:index + 3] == " - ":
                    stop = index
                    break
            label = raw[:stop]
            labels.append({"framework": "pytest", "raw_label": label,
                           "identity": pytest_identity(label), "raw_line": line, "line": lineno,
                           "detail_suffix": raw[stop:]})
    return labels


# ---------------------------------------------------------------------------
# Method-level identity (new): the one key the classifier compares on
# ---------------------------------------------------------------------------

#: `test_x (mod.Class)` (3.9) or `test_x (mod.Class.test_x)` (3.11), then an
#: optional subTest tail: ` [message]` and/or ` (param=value, ...)`.
_UNITTEST_LABEL = re.compile(r"^(?P<method>[^\s(]+) \((?P<qual>[^()\s]+)\)(?P<tail>.*)$")


def normalize(label: dict, suite: str) -> tuple:
    """(method key, subcase or None) for one extracted label, in the form
    `<suite file>::<Class>.<method>`. Module names, `__main__` included, map to the
    suite file the attempt ran; parameters are kept as the subcase, never folded into
    the key. Returns (None, None) for a label this form cannot read."""
    raw = label.get("raw_label") or ""
    if label.get("framework") == "unittest":
        match = _UNITTEST_LABEL.match(raw)
        if not match:
            return None, None
        method, parts = match["method"], match["qual"].split(".")
        if len(parts) >= 2 and parts[-1] == method:       # 3.11: mod.Class.method
            parts = parts[:-1]
        owner = parts[-1]
        tail = match["tail"].strip()
        return f"{suite}::{owner}.{method}", (tail or None)
    if label.get("framework") == "pytest":
        nodeid = pytest_identity(raw)
        path, _, rest = nodeid.partition("::")
        if not rest:
            return None, None
        subcase = None
        if "[" in rest and rest.endswith("]"):
            rest, _, param = rest.partition("[")
            subcase = param[:-1]
        segments = rest.split("::")
        key = ".".join(segments)
        return f"{suite}::{key}", subcase
    return None, None


# ---------------------------------------------------------------------------
# Evidence files, re-derivation, and the ONE classifier
# ---------------------------------------------------------------------------

SUMMARY_NAME = "suite-evidence.json"
ARCHIVE_NAME = "suite-evidence.tar"
SCHEMA = 1

MISSING, SKIPPED, STALE, TAMPERED, INCOMPLETE, COMPLETE = (
    "MISSING", "SKIPPED", "STALE", "TAMPERED", "INCOMPLETE", "COMPLETE")

#: Every status the runner reports other than green. RED and ERROR count as red on
#: the line; TIMEOUT, EMPTY and UNMEASURED are counted apart, never folded into green.
NON_GREEN = ("RED", "ERROR", "TIMEOUT", "EMPTY", "UNMEASURED")

#: Counts come ONLY from each framework's own final summary, anchored as whole lines at
#: the end of the attempt's output (Argus A195 evt 1440, ruling a). Text anywhere else,
#: task titles, test names or captured output, is never read for counts: an embedded
#: title reading "48 skipped" once turned the librarian suite's 3 failures into
#: 0 failed / 48 skipped (Metis G146 evt 711).
_UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in [\d.]+s$")
_UNITTEST_VERDICT = re.compile(r"^(OK|FAILED|NO TESTS RAN)(?: \((?P<body>.*)\))?$")
#: pytest's terminal summary, fenced with "=" or bare as `-q` (the runner's retry)
#: prints it: `3 passed, 1 skipped in 0.12s`, `no tests ran in 0.01s`, and a long run's
#: `in 61.23s (0:01:01)`.
_PYTEST_FINAL = re.compile(r"^(?:=+ )?(?P<body>\d+ [a-z]+(?:, \d+ [a-z]+)*|no tests ran) "
                           r"in [\d.]+s(?: \(\d+:\d{2}:\d{2}\))?(?: =+)?$")
#: pytest outcomes that are tests; warnings, deselected and reruns are not.
_PYTEST_TESTS = ("passed", "failed", "skipped", "xfailed", "xpassed", "error", "errors")
#: The per-suite numbers native_counts gives; the one home of the list derive() writes
#: and _json_matches_archive compares.
NATIVE_FIELDS = ("reported", "skipped", "executed", "failed", "errors")


def native_counts(text: str, kind: str = "script"):
    """{"reported", "skipped", "executed", "failed", "errors"} from the framework's own
    final summary, or None when the output carries none (a crash, a timeout).

    A script attempt reads unittest's last `Ran N tests in` line and the verdict line
    after it; failing that (a script that runs pytest), and for the runner's pytest
    retry, pytest's last terminal summary line. `reported` is the framework's total,
    which for unittest INCLUDES skipped tests; `executed` is reported minus skipped.

    MUTATION NOTE: 23365c0d0's `_counts` scanned every line for pytest words and let a
    match override the unittest summary; S3's real librarian output reads (0 failed,
    48 skipped) under that scan and (3, 0) here."""
    lines = [line.rstrip() for line in text.splitlines()]
    if kind != "pytest":
        ran = [i for i, line in enumerate(lines) if _UNITTEST_RAN.match(line)]
        if ran:
            for line in lines[ran[-1] + 1:]:
                verdict = _UNITTEST_VERDICT.match(line)
                if verdict:
                    parts = dict(p.strip().split("=", 1) for p in (verdict["body"] or "").split(",") if "=" in p)
                    reported = int(_UNITTEST_RAN.match(lines[ran[-1]]).group(1))
                    skipped = int(parts.get("skipped", 0))
                    return {"reported": reported, "skipped": skipped, "executed": reported - skipped,
                            "failed": int(parts.get("failures", 0)), "errors": int(parts.get("errors", 0))}
            return None
    finals = [match for match in (_PYTEST_FINAL.match(line.strip()) for line in lines) if match]
    if not finals:
        return None
    body = finals[-1]["body"]
    words = {} if body == "no tests ran" else {w: int(n) for n, w in (i.split(" ", 1) for i in body.split(", "))}
    reported = sum(n for w, n in words.items() if w in _PYTEST_TESTS)
    skipped = words.get("skipped", 0)
    return {"reported": reported, "skipped": skipped, "executed": reported - skipped,
            "failed": words.get("failed", 0), "errors": words.get("error", 0) + words.get("errors", 0)}


#: A skip reason as the suite printed it: unittest's verbose row (`test_x (mod.K) ...
#: skipped 'why'`) or pytest's `-rs` row. A suite run at unittest's default verbosity
#: prints no reason at all, and then none is recorded: the count still is.
_SKIP_REASONS = (re.compile(r" \.\.\. skipped (?P<reason>.+)$", re.M),
                 re.compile(r"^SKIPPED \[\d+\] (?P<reason>.+)$", re.M))


def _first_skip_reason(text: str):
    """The earliest skip reason in `text`, as printed, or None."""
    found = [m for m in (p.search(text) for p in _SKIP_REASONS) if m]
    if not found:
        return None
    return min(found, key=lambda m: m.start())["reason"].strip()[:300]


def _synthetic_identity(row) -> dict:
    """The only producer of `<suite file>::<STATUS>`: a non-green suite with no parsed
    failure still gets exactly one identity, so no red falls through (AC3)."""
    return {"key": f"{row['suite']}::{row['status']}", "subcase": None,
            "detail": (row.get("detail") or "")[:300]}


def _is_synthetic(key: str) -> bool:
    return key.rsplit("::", 1)[-1] in NON_GREEN


def derive(observed_dir) -> dict:
    """Statuses, counts and every failure identity, re-read from an observed archive.

    Never trusts a summary: this is what the classifier compares the summary against.
    Identities come from each non-green suite's non-zero attempts, through the promoted
    extractor, normalized to method level. Per suite, `reported`, `skipped`, `executed`,
    `failed` and `errors` come only from native_counts (None when no attempt printed a
    final summary); `tests` stays the runner's own count. A suite the runner called
    green that reported tests and executed none is EMPTY here, all skipped (Argus A195
    evt 1440, ruling c): the runner's results.json is untouched. `skips` lists each
    suite that skipped tests, with its first printed reason."""
    observed_dir = Path(observed_dir)
    rows = json.loads((observed_dir / "results.json").read_text(encoding="utf-8"))
    manifest = json.loads((observed_dir / "manifest.json").read_text(encoding="utf-8"))
    try:
        runner_out = json.loads((observed_dir / "runner-stdout.txt").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        runner_out = {}
    suites, skips = {}, []
    for row in rows:
        suite, status = row["suite"], row["status"]
        identities, counts, reason = {}, None, None
        for attempt in manifest["attempts"]:
            if attempt.get("suite") != suite:
                continue
            for channel in ("stdout", "stderr"):
                relative = attempt.get(channel)
                if not relative:
                    continue
                text = (observed_dir / relative).read_text(encoding="utf-8", errors="replace")
                got = native_counts(text, attempt.get("kind") or "script")
                if got is not None:
                    counts = got
                if reason is None:
                    reason = _first_skip_reason(text)
                if status == "green" or attempt.get("returncode") == 0:
                    continue
                for label in failure_labels(text):
                    key, subcase = normalize(label, suite)
                    if key is None:
                        continue
                    identities.setdefault((key, subcase), label["raw_line"][:300])
        counts = counts or dict.fromkeys(NATIVE_FIELDS)
        if status == "green" and counts["reported"] and counts["executed"] == 0:
            status, row = "EMPTY", dict(row, status="EMPTY", detail=f"all {counts['reported']} skipped")
        idents = [{"key": k, "subcase": s, "detail": d}
                  for (k, s), d in sorted(identities.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))]
        if status != "green" and not idents:
            idents = [_synthetic_identity(row)]
        suites[suite] = {"status": status, "tests": row.get("tests", 0), **counts,
                         "seconds": row.get("seconds"), "identities": idents}
        if counts["skipped"]:
            skips.append({"suite": suite, "skipped": counts["skipped"], "first_reason": reason})
    return {"suites": suites,
            "skips": sorted(skips, key=lambda s: s["suite"]),
            "environmental_skips": [s.get("suite") for s in runner_out.get("environmental_skips", [])],
            "deferred": [s.get("suite") for s in runner_out.get("deferred_suites", [])],
            "observer_complete": bool(manifest.get("capture_complete")),
            "observer_errors": list(manifest.get("errors") or [])}


def _counts_of(suites: dict) -> dict:
    statuses = [s["status"] for s in suites.values()]
    return {"files": len(statuses), "green": statuses.count("green"),
            "red": statuses.count("RED") + statuses.count("ERROR"),
            "timeout": statuses.count("TIMEOUT"), "empty": statuses.count("EMPTY"),
            "unmeasured": statuses.count("UNMEASURED"),
            "tests": sum(s.get("tests") or 0 for s in suites.values())}


def _probe_failures(probes) -> list:
    """Names of failed probes; the state reads this list and nothing else."""
    return sorted(name for name, probe in (probes or {}).items() if not probe.get("ok"))


def _incomplete_reasons(derived: dict, run: dict) -> list:
    """Every reason a capture is not complete, from the archive's own facts. The writer
    and the classifier both call this, so the summary and the verdict cannot disagree."""
    reasons = []
    if not derived["observer_complete"] or derived["observer_errors"]:
        reasons.append("observer archive incomplete: "
                       + "; ".join(derived["observer_errors"][:3] or ["declared incomplete"]))
    suites = derived["suites"]
    if not suites and (derived["environmental_skips"] or derived["deferred"]):
        reasons.append("every suite was skipped or deferred")
    elif not any(((s.get("tests") or 0) if s.get("executed") is None else s["executed"]) > 0
                 for s in suites.values()):
        reasons.append("no suite executed a test")
    # A suite that reported tests and executed none measured nothing (Argus A195 evt
    # 1440, ruling c). MUTATION NOTE: without this loop S3's real D5 output (Ran 6,
    # OK skipped=6) leaves a single-suite capture COMPLETE.
    for name, suite in sorted(suites.items()):
        if suite.get("reported") and suite.get("executed") == 0:
            reasons.append(f"{name}: all {suite['reported']} skipped")
    skipped = sorted(set(derived["environmental_skips"]) | set(derived["deferred"]))
    if skipped and suites:
        reasons.append("skipped or deferred in an included run: " + ", ".join(skipped))
    expected = set((run.get("population") or {}).get("expected") or [])
    missing, extra = sorted(expected - set(suites)), sorted(set(suites) - expected)
    if missing:
        reasons.append("population missing: " + ", ".join(missing))
    if extra:
        reasons.append("population unexpected: " + ", ".join(extra))
    failed = _probe_failures(run.get("probes"))
    if failed:
        reasons.append("probes failed: " + ", ".join(failed))
    unknown = (run.get("writes") or {}).get("unknown") or []
    if unknown:
        reasons.append("unknown writes: " + ", ".join(unknown[:10])
                       + (f" (+{len(unknown) - 10} more)" if len(unknown) > 10 else ""))
    if (run.get("head_before"), run.get("tree_before")) != (run.get("head_after"), run.get("tree_after")):
        reasons.append("HEAD or tree moved during the run")
    if run.get("index_hashes_before") != run.get("index_hashes_after"):
        reasons.append("index hash changed during the run")
    return reasons


def _json_matches_archive(summary, derived) -> bool:
    """True when the summary json agrees with the re-derivation from the archive.

    Each suite's native counts are compared EXACTLY: present, the same type and the same
    value, so None ("no summary was printed") and 0 are different answers, and neither
    true nor 1.0 passes for 1 (Argus A195 evt 1444, from Metis G146 evt 714: all five
    could be edited without reading TAMPERED)."""
    def ident_set(suite):
        return sorted((i["key"], i.get("subcase")) for i in suite.get("identities") or [])

    def same(theirs, ours, key):
        return key in theirs and type(theirs[key]) is type(ours[key]) and theirs[key] == ours[key]
    left, right = summary.get("suites") or {}, derived["suites"]
    if set(left) != set(right):
        return False
    for name, ours in right.items():
        theirs = left[name]
        if not isinstance(theirs, dict):
            return False
        if (theirs.get("status"), theirs.get("tests")) != (ours["status"], ours["tests"]):
            return False
        if ident_set(theirs) != ident_set(ours):
            return False
        if not all(same(theirs, ours, key) for key in NATIVE_FIELDS):
            return False
    return (summary.get("counts") == _counts_of(right)
            and summary.get("skips") == derived["skips"]
            and summary.get("run") == derived.get("run"))


def _baseline_map(doc: dict) -> dict:
    """suite -> {"status", "tests", "identities": {method key: [subcase or None, ...]}}."""
    out = {}
    for name, suite in (doc.get("suites") or {}).items():
        identities = {}
        for ident in suite.get("identities") or []:
            identities.setdefault(ident["key"], []).append(ident.get("subcase"))
        out[name] = {"status": suite.get("status"), "tests": suite.get("tests") or 0,
                     "identities": identities}
    return out


def _baseline_failed(baseline, suite, identity) -> bool:
    """Per-identity lookup: did the baseline fail this method key, and, when this
    failure has a subcase, that same subcase? `baseline` maps suite to
    {"status", "identities"}."""
    subcases = ((baseline.get(suite) or {}).get("identities") or {}).get(identity["key"])
    if subcases is None:
        return False
    if identity.get("subcase") is None:
        return True
    return identity["subcase"] in subcases


def _measured_with_named_results(entry) -> bool:
    if not entry:
        return False
    if entry.get("status") == "green":
        return (entry.get("tests") or 0) > 0
    if entry.get("status") in ("EMPTY", "UNMEASURED", "TIMEOUT"):
        return False
    return any(not _is_synthetic(k) for k in entry.get("identities") or {})


def _class_of(baseline, suite, identity) -> str:
    """pre_existing, new or unknown. `unknown` is never pre-existing."""
    if baseline is None:
        return "unknown"
    if _baseline_failed(baseline, suite, identity):
        return "pre_existing"
    entry = baseline.get(suite)
    if not _measured_with_named_results(entry):
        return "unknown"
    subcases = entry["identities"].get(identity["key"])
    if subcases is not None and identity.get("subcase") is not None \
            and all(s is None for s in subcases):
        return "unknown"
    return "new"


@dataclass
class SuiteResult:
    state: str
    detail: str = ""
    reasons: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    classes: dict = field(default_factory=lambda: {"pre_existing": [], "new": [], "unknown": []})
    failed_probes: list = field(default_factory=list)
    writes: dict = field(default_factory=lambda: {"generated": [], "unknown": []})
    skips: list = field(default_factory=list)
    baseline: dict = None

    @property
    def needs_reason(self) -> bool:
        return self.state != COMPLETE or bool(self.classes["new"] or self.classes["unknown"])


def _safe_extract(tar_path: Path, into: Path) -> None:
    with tarfile.open(tar_path) as tar:
        for member in tar.getmembers():
            name = member.name
            if name.startswith("/") or ".." in Path(name).parts or not (member.isfile() or member.isdir()):
                raise ValueError(f"unsafe archive member: {name}")
        tar.extractall(into)


def _read_manifest(root: Path) -> dict:
    listed = {}
    for line in (root / "manifest.sha256").read_text(encoding="utf-8").splitlines():
        if line.strip():
            sha, name = line.split("  ", 1)
            listed[name] = sha
    return listed


#: verify_archive errors that are the observer's own record of a gap (it retained less
#: than a full run), not damage to what it retained. They read INCOMPLETE through the
#: manifest's capture_complete, never TAMPERED.
_DECLARED_GAPS = (re.compile(r"^capture declared incomplete$"), re.compile(r"^no captured attempts$"),
                  re.compile(r"^results/attempt coverage mismatch or empty results$"),
                  re.compile(r"^attempt \d+ missing (stdout|stderr)$"))


def _declared_gap(error: str) -> bool:
    return any(p.match(error) for p in _DECLARED_GAPS)


def _load_baseline(recorded) -> tuple:
    """(baseline map or None, info dict, tampered reason or None)."""
    if not recorded:
        return None, None, None
    info = dict(recorded)
    if recorded.get("problem"):
        return None, info, None
    try:
        data = Path(recorded["source"]).read_bytes()
    except OSError as exc:
        info["problem"] = f"unavailable: {type(exc).__name__}"
        return None, info, None
    if digest(data) != recorded.get("sha256"):
        return None, info, f"baseline {recorded['source']} no longer matches its recorded sha256"
    return _baseline_map(json.loads(data)), info, None


def classify(folder, proof) -> SuiteResult:
    """The only place a suite-evidence state is decided. Reads the folder's summary and
    archive, re-derives from the archive, and never trusts the summary's counts."""
    folder = Path(folder)
    summary_path = folder / SUMMARY_NAME
    if not summary_path.is_file():
        return SuiteResult(MISSING, "no suite evidence in this folder")
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return SuiteResult(TAMPERED, f"summary unreadable: {type(exc).__name__}")
    if summary.get("state") == SKIPPED:
        return SuiteResult(SKIPPED, summary.get("reason") or "no reason recorded")
    if (summary.get("release_commit"), summary.get("content_sha256")) != (
            proof.get("release_commit"), proof.get("content_sha256")):
        return SuiteResult(STALE, f"evidence is for {str(summary.get('release_commit'))[:12]}, "
                                  f"the proof is for {str(proof.get('release_commit'))[:12]}")
    if summary.get("complete") is not True and "archive_sha256" not in summary:
        # A failure marker: the capture never produced an archive, so there is nothing
        # to verify or re-derive. An archive-bearing summary is verified in full below,
        # whatever it says about itself.
        return SuiteResult(INCOMPLETE, reasons=list(summary.get("reasons") or ["capture did not complete"]))
    tar_path = folder / ARCHIVE_NAME
    if not tar_path.is_file():
        return SuiteResult(TAMPERED, "archive missing")
    # The archive's own bytes first: an edit in header padding changes no member, and
    # would pass every member hash below.
    if digest(tar_path.read_bytes()) != summary.get("archive_sha256"):
        return SuiteResult(TAMPERED, "archive bytes do not match the summary")
    with tempfile.TemporaryDirectory(prefix="suite-evidence-read-") as tmp:
        root = Path(tmp)
        try:
            _safe_extract(tar_path, root)
            manifest_bytes = (root / "manifest.sha256").read_bytes()
            listed = _read_manifest(root)
        except (OSError, ValueError, tarfile.TarError) as exc:
            return SuiteResult(TAMPERED, f"archive unreadable: {type(exc).__name__}: {exc}")
        if digest(manifest_bytes) != summary.get("archive_manifest_sha256"):
            return SuiteResult(TAMPERED, "archive manifest does not match the summary")
        present = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()} - {"manifest.sha256"}
        if present != set(listed):
            return SuiteResult(TAMPERED, "archive members differ from its manifest")
        for name, sha in listed.items():
            if digest((root / name).read_bytes()) != sha:
                return SuiteResult(TAMPERED, f"archive member edited: {name}")
        damage = [e for e in verify_archive(root / "observed") if not _declared_gap(e)]
        if damage:
            return SuiteResult(TAMPERED, "observer archive: " + "; ".join(damage[:3]))
        derived = derive(root / "observed")
        derived["run"] = json.loads((root / "capture" / "run.json").read_text(encoding="utf-8"))
    if not _json_matches_archive(summary, derived):
        return SuiteResult(TAMPERED, "the summary json disagrees with the archive")
    baseline, info, tampered = _load_baseline(summary.get("baseline"))
    if tampered:
        return SuiteResult(TAMPERED, tampered)
    run = derived["run"]
    result = SuiteResult(COMPLETE, counts=_counts_of(derived["suites"]),
                         failed_probes=_probe_failures(run.get("probes")),
                         writes={"generated": list((run.get("writes") or {}).get("generated") or []),
                                 "unknown": list((run.get("writes") or {}).get("unknown") or [])},
                         skips=derived["skips"], baseline=info)
    for suite, entry in sorted(derived["suites"].items()):
        if entry["status"] == "green":
            continue
        for ident in entry["identities"]:
            label = ident["key"] + (f" {ident['subcase']}" if ident.get("subcase") else "")
            result.classes[_class_of(baseline, suite, ident)].append(label)
    result.reasons = _incomplete_reasons(derived, run)
    if result.reasons:
        result.state = INCOMPLETE
    return result


def _baseline_phrase(info) -> str:
    if not info:
        return "baseline: not pinned"
    text = f"vs v{info.get('release')}"
    notes = []
    if info.get("bootstrap"):
        notes.append("bootstrap")
    if info.get("integrity_valid") is False:
        notes.append("integrity_valid false")
    if info.get("state") and info.get("state") != COMPLETE:
        notes.append(f"baseline {info['state']}")
    if info.get("problem"):
        notes.append(f"baseline {info['problem']}")
    return text + (f" ({', '.join(notes)})" if notes else "")


def render_line(result: SuiteResult) -> str:
    """The only formatter of the suites line. --verify and the publisher print this."""
    if result.state in (MISSING, SKIPPED, STALE, TAMPERED):
        return f"suites: {result.state} — {result.detail}"
    head = f"suites: {result.state}"
    if result.state == INCOMPLETE:
        head += f" ({'; '.join(result.reasons)})"
    if not result.counts:
        return head
    c, k = result.counts, result.classes
    new = f"{len(k['new'])} new" + (f": {', '.join(k['new'])}" if k["new"] else "")
    # A skip is counted on the line, never read as clean (Argus A195 evt 1437).
    skipped, skipping = sum(s["skipped"] for s in result.skips), len(result.skips)
    counts = (f"{c['files']} files, {c['green']} green, {c['red']} red "
              f"({len(k['pre_existing'])} pre-existing, {new}, {len(k['unknown'])} unknown), "
              f"{c['empty']} empty, {c['timeout']} timeout"
              + (f", {c['unmeasured']} unmeasured" if c.get("unmeasured") else "")
              + f", {skipped} skipped"
              + (f" in {skipping} suite{'' if skipping == 1 else 's'}" if skipping else ""))
    probes = ("probes ok" if not result.failed_probes
              else "probes failed: " + ", ".join(result.failed_probes))
    writes = f"writes: {len(result.writes['generated'])} generated"
    if result.writes["unknown"]:
        writes += f", {len(result.writes['unknown'])} unknown"
    return f"{head} {_baseline_phrase(result.baseline)} — {counts}; {probes}; {writes}"


# ---------------------------------------------------------------------------
# The baseline, pinned explicitly, once, at capture (Metis event 681)
# ---------------------------------------------------------------------------

BOOTSTRAP_RELEASE = "1.100.1"
BOOTSTRAP_COMMIT = "7bfb932e942cefbe37ef0fc7c5c1423c03cd5338"
BOOTSTRAP_REL = Path("boards/argus/v1101/suite-evidence/bootstrap-v1.100.1.json")


class UsageError(ValueError):
    """A baseline pin that can only be a mistake: the operator must correct the command."""


def resolve_baseline(release, *, candidate_version, candidate_folder, releases_dir,
                     bootstrap_path) -> dict:
    """The baseline record a capture stores, or None when nothing is pinned.

    `.tropo/version.md` is stamped to the candidate before preparation and a record's
    `status: done` can be wrong (v1.100.1 published while its close failed), so neither
    is ever the source: the preparer names the verified prior publication.
      * the pin must differ from the candidate, and a re-capture never reads the
        candidate folder's own evidence (both are usage errors);
      * the named release's folder suite-evidence.json is used when present;
      * otherwise ONLY 1.100.1 may use the tracked bootstrap, whose recorded
        release_commit must be BOOTSTRAP_COMMIT;
      * any other pin with no retained evidence records the problem, and every red
        then reads unknown.
    """
    if not release:
        return None
    release = str(release).lstrip("v")
    if release == str(candidate_version).lstrip("v"):
        raise UsageError(f"--baseline-release {release} is the candidate itself")
    folder_evidence = Path(releases_dir) / f"v{release}" / SUMMARY_NAME
    if Path(candidate_folder).resolve() == folder_evidence.parent.resolve():
        raise UsageError("a capture never reads its own folder's evidence as baseline")
    if folder_evidence.is_file():
        data = folder_evidence.read_bytes()
        doc = json.loads(data)
        proof_path = folder_evidence.parent / "release-proof.json"
        try:
            state = classify(folder_evidence.parent, json.loads(proof_path.read_text())).state
        except (OSError, ValueError):
            state = "unverifiable (no readable release-proof.json)"
        return {"release": release, "source": str(folder_evidence), "sha256": digest(data),
                "release_commit": doc.get("release_commit"), "state": state,
                "bootstrap": False, "integrity_valid": None}
    if release == BOOTSTRAP_RELEASE:
        data = Path(bootstrap_path).read_bytes()
        doc = json.loads(data)
        if doc.get("release_commit") != BOOTSTRAP_COMMIT:
            raise UsageError(f"the bootstrap records {doc.get('release_commit')}, not {BOOTSTRAP_COMMIT}")
        return {"release": release, "source": str(bootstrap_path), "sha256": digest(data),
                "release_commit": BOOTSTRAP_COMMIT, "state": doc.get("state", "bootstrap"),
                "bootstrap": True, "integrity_valid": doc.get("integrity_valid")}
    return {"release": release, "source": str(folder_evidence), "sha256": None,
            "release_commit": None, "state": None, "bootstrap": False, "integrity_valid": None,
            "problem": "no retained evidence for this release"}


# ---------------------------------------------------------------------------
# The summary writer: the capture and the fixtures write evidence the same way
# ---------------------------------------------------------------------------

def write_evidence(folder, proof, observed_dir, run, baseline=None, *,
                   started_at=None, finished_at=None) -> dict:
    """Pack `observed_dir` and the run facts into suite-evidence.tar and write
    suite-evidence.json beside it. Files are staged in a temp directory and moved into
    `folder` last, so an interruption never leaves a foreign name."""
    folder = Path(folder)
    derived = derive(observed_dir)
    derived["run"] = run
    reasons = _incomplete_reasons(derived, run)
    with tempfile.TemporaryDirectory(prefix="suite-evidence-stage-") as tmp:
        stage = Path(tmp)
        tar_path = stage / ARCHIVE_NAME
        members = {}
        with tarfile.open(tar_path, "w") as tar:
            for path in sorted(Path(observed_dir).rglob("*")):
                if path.is_file():
                    name = "observed/" + path.relative_to(observed_dir).as_posix()
                    members[name] = digest(path.read_bytes())
                    tar.add(path, arcname=name)
            run_bytes = (json.dumps(run, indent=1, sort_keys=True) + "\n").encode("utf-8")
            run_file = stage / "run.json"
            run_file.write_bytes(run_bytes)
            members["capture/run.json"] = digest(run_bytes)
            tar.add(run_file, arcname="capture/run.json")
            manifest = "".join(f"{sha}  {name}\n" for name, sha in sorted(members.items())).encode("utf-8")
            manifest_file = stage / "manifest.sha256"
            manifest_file.write_bytes(manifest)
            tar.add(manifest_file, arcname="manifest.sha256")
        population = (run.get("population") or {}).get("expected") or []
        summary = {
            "schema": SCHEMA,
            "release_commit": proof.get("release_commit"),
            "content_sha256": proof.get("content_sha256"),
            "runner_sha256": run.get("runner_sha256"),
            "run": run,
            "population": {"expected": sorted(population), "observed": sorted(derived["suites"]),
                           "missing": sorted(set(population) - set(derived["suites"])),
                           "extra": sorted(set(derived["suites"]) - set(population))},
            "suites": derived["suites"],
            "counts": _counts_of(derived["suites"]),
            "skips": derived["skips"],
            "writes": run.get("writes") or {"generated": [], "unknown": []},
            "baseline": baseline,
            "complete": not reasons,
            "reasons": reasons,
            "archive_manifest_sha256": digest(manifest),
            "archive_sha256": digest(tar_path.read_bytes()),
            "started_at": started_at,
            "finished_at": finished_at,
        }
        json_path = stage / SUMMARY_NAME
        json_path.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        folder.mkdir(parents=True, exist_ok=True)
        # The archive lands before the summary: a reader that finds the summary finds
        # the archive it names.
        _move_into(tar_path, folder / ARCHIVE_NAME)
        _move_into(json_path, folder / SUMMARY_NAME)
    return summary


def _move_into(src: Path, dst: Path) -> None:
    """Copy to a dot-name BESIDE the release folder, then rename into it: `dst` is
    absent, the previous file, or the complete new one, and an interruption leaves its
    partial file outside the folder, where it can never become a foreign name that
    stops the next build (release_folder refuses anything it did not write)."""
    tmp = dst.parent.parent / f".{dst.parent.name}.{dst.name}.{os.getpid()}.part"
    with open(src, "rb") as reader, open(tmp, "wb") as writer:
        while True:
            chunk = reader.read(1 << 20)
            if not chunk:
                break
            writer.write(chunk)
    os.replace(tmp, dst)


def write_marker(folder, proof, *, state, reason) -> dict:
    """A summary with no archive: SKIPPED (with its reason) or a failed capture
    (complete false with the reason, which reads INCOMPLETE). Removes a stale archive so
    a marker can never sit beside another run's tar."""
    folder = Path(folder)
    summary = {"schema": SCHEMA, "release_commit": proof.get("release_commit"),
               "content_sha256": proof.get("content_sha256"), "reason": reason}
    if state == SKIPPED:
        summary["state"] = SKIPPED
    else:
        summary.update({"complete": False, "reasons": [reason]})
    stale_tar = folder / ARCHIVE_NAME
    if stale_tar.exists():
        stale_tar.unlink()
    with tempfile.TemporaryDirectory(prefix="suite-evidence-marker-") as tmp:
        staged = Path(tmp) / SUMMARY_NAME
        staged.write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        _move_into(staged, folder / SUMMARY_NAME)
    return summary


# ---------------------------------------------------------------------------
# The capture: one full-population run for the exact commit, in a fresh prepared root
# ---------------------------------------------------------------------------

#: Writes a run may make that are expected and recorded, never counted as unknown. The
#: one home of this list; the capture is its only reader.
GENERATED_PATHS = (
    ".tropo-studio/cache/**",
    "boards/po/studio-map.html",
    "**/__pycache__/**",
    ".pytest_cache/**",
    ".tropo-studio/slow-suite-runs.json",
    # The lock any index write leaves, the capture's own index preparation included (gitignored).
    ".tropo-studio/locks/**",
    # Rule 16 (events capsule): what every wrapped tool call may write in a Studio, the
    # tool-call log's folder and the per-clone machine id it is named by. READ from the
    # one home, lib/tool_log.py, never retyped (Argus A195 evt 1450, f015a5837208).
    *(path + "**" if path.endswith("/") else path for path in tool_log.OBSERVATIONAL_PATHS),
)

#: Removed from the environment of everything the capture runs (the v1.100.1 scrub).
SCRUBBED_ENV = ("PYTHONPATH", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "GIT_PAGER")

NESTED_ENV = "TROPO_SUITE_CAPTURE_ACTIVE"
RUNNER_REL = "vault/tools/tropo-run-suites.py"
INDEX_PREP = ("vault/tools/tropo-rebuild-index.py", "--apply", "--no-genesis", "--skip-rehydrate")
DEFAULT_TIMEOUT, MAX_TIMEOUT = 600, 3600


class CaptureIncomplete(RuntimeError):
    """The capture cannot produce evidence; the reason is written as complete false."""


def _nested_capture_active():
    """The outer capture's id when a capture is already running, else None."""
    return os.environ.get(NESTED_ENV) or None


def _scrubbed_env(extra=None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k not in SCRUBBED_ENV}
    env.update(extra or {})
    return env


_INSTRUMENT_TELEMETRY: list = []


def _instrument_env() -> dict:
    """The environment of what the capture itself runs in the root (the index
    preparation, the probes): the scrub, plus a telemetry root OUTSIDE the root and
    TROPO_ORIGIN=test, so a wrapped tool's Rule-16 write lands there, never in the tree
    the capture measures. An instrument must not write into what it measures (Argus
    A195 evt 1450, ruling 3); the preparation's shard was untracked tree state before
    the run began, and made test_f1_step14a skip the release gates."""
    if not _INSTRUMENT_TELEMETRY:
        _INSTRUMENT_TELEMETRY.append(tempfile.mkdtemp(prefix="suite-capture-telemetry-"))
    return _scrubbed_env({tool_log.ROOT_ENV: _INSTRUMENT_TELEMETRY[0], "TROPO_ORIGIN": "test"})


def _git(root, *args, check=True) -> str:
    return subprocess.run(["git", "-C", str(root), *args], env=_scrubbed_env(), cwd=str(root),
                          capture_output=True, text=True, check=check).stdout


def _require_full_history(root):
    """The reason `root` cannot be the execution root, or None: a shallow clone lacks
    the side-branch commits three suites pin, so its reds would be unexplained."""
    if _git(root, "rev-parse", "--is-shallow-repository").strip() == "true":
        return f"execution root {root} is a shallow clone"
    return None


def _repo_dir(repo) -> Path:
    """`repo` as a directory both git and a process can use.

    The build passes --repo as <studio>/.git. In an ordinary clone that is a directory; in
    a linked worktree (and a submodule) it is a FILE, 'gitdir: <path>', which git follows
    but a process cannot use as its working directory. _git runs with cwd=repo, so AC10's
    first real run, from a worktree, read INCOMPLETE: NotADirectoryError (talos-t92,
    2026-09-26). A gitfile resolves to its COMMON git directory, which holds every object
    and ref the clone and the history fetch read; an unresolvable one is returned as given,
    so the clone below still fails loud and names it."""
    repo = Path(repo)
    if not repo.is_file():
        return repo
    top = repo.parent
    done = subprocess.run(["git", "-C", str(top), "rev-parse", "--git-common-dir"],
                          env=_scrubbed_env(), cwd=str(top), capture_output=True, text=True)
    common = done.stdout.strip()
    if done.returncode != 0 or not common:
        return repo
    path = Path(common)
    return path if path.is_absolute() else (top / path).resolve()


def _clone_root(repo, commit, dest) -> str:
    """Clone `commit` into `dest`, detached. The source honors the build's --repo
    (Metis evt 678): the repo itself when it has full history, else its origin URL."""
    repo = Path(repo)
    source = str(repo)
    if _git(repo, "rev-parse", "--is-shallow-repository").strip() == "true":
        source = _git(repo, "remote", "get-url", "origin").strip()
    done = subprocess.run(["git", "clone", "-q", "--no-checkout", source, str(dest)],
                          env=_scrubbed_env(), capture_output=True, text=True)
    if done.returncode != 0:
        raise CaptureIncomplete(f"clone from {source} failed: {done.stderr.strip()[-300:]}")
    checkout = subprocess.run(["git", "-C", str(dest), "-c", "advice.detachedHead=false",
                               "checkout", "-q", "--detach", commit],
                              env=_scrubbed_env(), capture_output=True, text=True)
    if checkout.returncode != 0:
        raise CaptureIncomplete(f"checkout of {commit} failed: {checkout.stderr.strip()[-300:]}")
    return source


#: Argus A195 ruling 1406, as ruled.
HISTORY_REFSPEC = "+refs/heads/*:refs/remotes/origin/*"


def _fetch_history(root, repo) -> dict:
    """Bring --repo's origin branches into the root, so side-branch fixture commits exist
    for the suites that pin them (Argus A195 ruling 1406, no hardcoded commit list).

    Remote-tracking refs are enough because the root is never shallow
    (_require_full_history): a suite's own `git clone --bare --shared` of it, as
    test_release_folder makes for v1.98.0's ff7267cd, borrows the root's objects through
    alternates. From a SHALLOW checkout git falls back to pack transfer, and a bare clone
    then carries only branch heads, which is how talos-t91 first saw ff7267cd missing, in
    a shallow working clone and not in any capture root.

    With no origin the capture proceeds as `local-only`, and a red from a missing fixture
    commit then reads new or unknown with the reason; a failed fetch is recorded the
    same way, never raised."""
    try:
        url = _git(repo, "remote", "get-url", "origin", check=False).strip()
    except OSError:
        url = ""
    if not url:
        return {"source": "local-only"}
    # Tags too (Argus A195, evt 1408): the pinned fixture commits now also carry tags on
    # origin (fixture/v198-rebuild-ff7267cd and two more), so a commit that survives
    # only through its tag still reaches the root.
    done = subprocess.run(["git", "-C", str(root), "fetch", "-q", "--tags", url, HISTORY_REFSPEC],
                          env=_scrubbed_env(), capture_output=True, text=True)
    if done.returncode != 0:
        return {"source": f"local-only (fetch from {url} failed)",
                "error": done.stderr.strip()[-300:]}
    return {"source": url, "refspec": HISTORY_REFSPEC, "tags": True}


def _index_hashes(root) -> dict:
    return {p.relative_to(root).as_posix(): digest(p.read_bytes())
            for p in sorted(Path(root, "vault").glob("00-*")) if p.is_file()}


def _prepare_index(root) -> dict:
    done = subprocess.run([sys.executable, *INDEX_PREP], cwd=str(root), env=_instrument_env(),
                          capture_output=True, text=True)
    return {"command": ["python3", *INDEX_PREP], "returncode": done.returncode,
            "stdout": done.stdout[-20000:], "stderr": done.stderr[-20000:]}


def run_probes() -> dict:
    """Three environment facts a suite may silently depend on, each recorded."""
    import socket
    import stat
    probes = {}
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
        probes["socket"] = {"ok": True, "detail": "bound 127.0.0.1:0"}
    except OSError as exc:
        probes["socket"] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    try:
        os.kill(1, 0)
        probes["pid1"] = {"ok": True, "detail": "visible"}
    except PermissionError:
        probes["pid1"] = {"ok": True, "detail": "visible (PermissionError)"}
    except OSError as exc:
        probes["pid1"] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    sock_path = os.environ.get("SSH_AUTH_SOCK")
    try:
        if not sock_path or not stat.S_ISSOCK(os.stat(sock_path).st_mode):
            raise OSError("SSH_AUTH_SOCK does not name a socket")
        rc = subprocess.run(["ssh-add", "-l"], capture_output=True, timeout=10,
                            env=_instrument_env()).returncode
        probes["ssh_agent"] = {"ok": rc in (0, 1), "detail": f"ssh-add -l exit {rc}"}
    except (OSError, subprocess.SubprocessError) as exc:
        probes["ssh_agent"] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    return probes


def timeout_for(baseline_doc) -> int:
    """max(600, twice the longest non-TIMEOUT suite in the baseline), rounded up to a
    whole minute, capped at 3,600. The v1.100.1 bootstrap's 960.2 s gives 1,980."""
    longest = 0.0
    for suite in ((baseline_doc or {}).get("suites") or {}).values():
        if suite.get("status") != "TIMEOUT" and isinstance(suite.get("seconds"), (int, float)):
            longest = max(longest, float(suite["seconds"]))
    wanted = max(DEFAULT_TIMEOUT, 2 * longest)
    return int(min(MAX_TIMEOUT, -(-wanted // 60) * 60))


def _snapshot(root) -> dict:
    """HEAD, tree, and every status line with a content hash, ignored paths included."""
    lines = _git(root, "status", "--porcelain=v1", "--ignored", "--untracked-files=all").splitlines()
    entries = {}
    for line in lines:
        path = line[3:]
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        target = Path(root, path)
        sha = digest(target.read_bytes()) if target.is_file() else None
        entries[path] = [line[:2], sha]
    return {"head": _git(root, "rev-parse", "HEAD").strip(),
            "tree": _git(root, "rev-parse", "HEAD^{tree}").strip(), "entries": entries}


def _glob_regex(pattern: str):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("**", i):
            out, i = out + ".*", i + 2
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(out + r"\Z")


_GENERATED = [_glob_regex(p) for p in GENERATED_PATHS]


def split_writes(before: dict, after: dict) -> dict:
    """Every path whose status or content changed, as generated or unknown-write."""
    changed = sorted(path for path, entry in after["entries"].items()
                     if before["entries"].get(path) != entry)
    changed += sorted(path for path in before["entries"] if path not in after["entries"])
    generated = [p for p in changed if any(r.match(p) for r in _GENERATED)]
    return {"generated": generated, "unknown": [p for p in changed if p not in generated]}


def expected_population(root, commit) -> list:
    """Exactly the top-level vault/tools/tests/test_*.py at the commit: the runner's glob."""
    names = []
    for line in _git(root, "ls-tree", f"{commit}:{TEST_HOME.rstrip('/')}").splitlines():
        meta, name = line.split("\t", 1)
        if meta.split()[1] == "blob" and name.startswith("test_") and name.endswith(".py"):
            names.append(name)
    return sorted(names)


@contextlib.contextmanager
def _run_environment(capture_id):
    """The observed run's environment: the scrub, plus the nested-capture marker."""
    saved = dict(os.environ)
    try:
        for key in list(os.environ):
            if key.startswith("GIT_") or key in SCRUBBED_ENV:
                del os.environ[key]
        os.environ[NESTED_ENV] = capture_id
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def _now() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def capture(folder, proof, *, repo=None, baseline=None, baseline_doc=None, root=None,
            tests_dir=None, timeout=None) -> dict:
    """Capture suite evidence for `proof` into `folder`. Never raises and never touches
    the proof: every failure writes a summary with complete false and the reason.

    `baseline` is the record resolve_baseline() returned (None: not pinned). `root`,
    `tests_dir` and `timeout` are in-process seams for the fixtures, never flags."""
    folder = Path(folder)
    outer = _nested_capture_active()
    if outer:
        return write_marker(folder, proof, state=SKIPPED, reason=f"nested inside capture {outer}")
    capture_id = os.urandom(8).hex()
    started = _now()
    try:
        with tempfile.TemporaryDirectory(prefix="suite-capture-") as tmp:
            stage = Path(tmp)
            commit = proof["release_commit"]
            if root is None:
                root = stage / "root"
                repo = _repo_dir(repo)
                source = _clone_root(repo, commit, root)
                history = _fetch_history(root, repo)
            else:
                root, source = Path(root), "in-process root seam"
                history = {"source": "in-process root seam"}
            shallow = _require_full_history(root)
            if shallow:
                raise CaptureIncomplete(shallow)
            index_prep = _prepare_index(root)
            if index_prep["returncode"] != 0:
                raise CaptureIncomplete(f"index preparation exited {index_prep['returncode']}: "
                                        f"{index_prep['stderr'][-300:]}")
            index_before = _index_hashes(root)
            probes = run_probes()
            if baseline_doc is None and baseline and baseline.get("sha256"):
                baseline_doc = json.loads(Path(baseline["source"]).read_text(encoding="utf-8"))
            used_timeout = timeout or timeout_for(baseline_doc)
            before = _snapshot(root)
            population = expected_population(root, commit)
            options = ["--include-environmental", "--include-slow",
                       "--timeout", str(used_timeout), "--json"]
            with _run_environment(capture_id):
                manifest = observe_runner(root / RUNNER_REL, stage / "observed", options, tests_dir)
            after = _snapshot(root)
            run = {"capture_id": capture_id, "root_source": source, "execution_root": str(root),
                   "history_source": history["source"], "history": history,
                   "commit": commit, "runner_sha256": manifest.get("runner_sha256"),
                   "runner_exit_code": manifest.get("runner_exit_code"), "options": options,
                   "index_preparation": index_prep, "index_hashes_before": index_before,
                   "index_hashes_after": _index_hashes(root), "probes": probes,
                   "timeout": used_timeout, "head_before": before["head"], "head_after": after["head"],
                   "tree_before": before["tree"], "tree_after": after["tree"],
                   "status_before": before["entries"], "status_after": after["entries"],
                   "writes": split_writes(before, after), "population": {"expected": population}}
            return write_evidence(folder, proof, stage / "observed", run, baseline,
                                  started_at=started, finished_at=_now())
    except Exception as exc:
        return write_marker(folder, proof, state=INCOMPLETE,
                            reason=f"capture failed: {type(exc).__name__}: {exc}")


# ---------------------------------------------------------------------------
# The bootstrap: Metis G146's v1.100.1 capture, converted once, reproducibly
# ---------------------------------------------------------------------------

BOOTSTRAP_SOURCE = "boards/metis/v1100-post-ship/full-candidate-02/capture"
BOOTSTRAP_COMPARISON = "boards/metis/v1100-post-ship/full-candidate-02-comparison-final-2/comparison.json"


def bootstrap_from_capture(studio_root) -> dict:
    """The first baseline, from her retained full capture of the published v1.100.1
    commit, through the same derive() every capture uses. Deterministic: re-running it
    over the same retained files reproduces the tracked bootstrap byte for byte.

    It carries that capture's own integrity state: her final comparison records
    integrity_valid false (post-run tracked status dirty: two generated writes and the
    event-stream leak, f01511bac2fe), and the line says so wherever it is the baseline."""
    root = Path(studio_root)
    capture_dir = root / BOOTSTRAP_SOURCE
    manifest = json.loads((capture_dir / "manifest.json").read_text(encoding="utf-8"))
    comparison_path = root / BOOTSTRAP_COMPARISON
    comparison = json.loads(comparison_path.read_text(encoding="utf-8"))
    derived = derive(capture_dir)
    return {
        "schema": SCHEMA, "kind": "bootstrap", "release": BOOTSTRAP_RELEASE,
        "release_commit": manifest["source_commit"], "state": "bootstrap",
        "source_capture": BOOTSTRAP_SOURCE,
        "source_manifest_json_sha256": digest((capture_dir / "manifest.json").read_bytes()),
        "source_manifest_sha256_file": (capture_dir / "manifest.sha256").read_text().strip(),
        "source_archive_errors": verify_archive(capture_dir),
        "integrity_valid": comparison.get("integrity_valid"),
        "integrity_issues": comparison.get("issues"),
        "integrity_source": BOOTSTRAP_COMPARISON,
        "integrity_source_sha256": digest(comparison_path.read_bytes()),
        "converter": "vault/tools/lib/suite_capture.py bootstrap_from_capture (derive)",
        "counts": _counts_of(derived["suites"]),
        "suites": derived["suites"],
    }


def bootstrap_bytes(doc: dict) -> bytes:
    return (json.dumps(doc, indent=1, sort_keys=True) + "\n").encode("utf-8")
