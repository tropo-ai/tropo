#!/usr/bin/env python3
"""Reader census for a landing commit (dev-spec f0154b0493ed, AC22). Talos T106.

usage: python3 -B vault/tools/tests/run_census_f0154b0493ed.py --tip <commit> --parent <its parent> --out <json>
           [--repo <root>] [--state-source <root>] [--timeout <seconds per suite, given to the runner too>]
           [--only <suite>[,<suite>...]] [--list]

For the files the landing commit changed, find every test suite under vault/tools/tests that names one (by path,
file name, stem or underscore stem: a record's readers by every name it goes by, except a crew evidence file, which a suite
reads only by its whole path: report.md and control.log are common words, f015251568b4), run each at the TIP, and run every
suite that is not green at the PARENT too. A suite passes the census when it is green at the tip, or when it is red in
exactly the way it was red on the parent: complete direct-run evidence and the same failing tests, ignoring only minted
projection filenames in subtest labels (retaining their multiplicity), read from the suite's own
unittest output (the runner's one-line `detail` names only the first failure, and a second failure would hide behind it).
Exit 0 when every reader passes; exit 1 when any is newly red or red in a different way, and the JSON names it.

Each commit is checked out into its own detached worktree under a scratch folder this tool creates and removes; the
Studio's tree is never touched. Tracked and untracked files are restored before every run (a suite once re-rendered a
board and flipped a neighbour's verdict). A fresh worktree also carries none of the generated state git ignores (the vault
index, the nav tree): GENERATED_STATE is snapshotted from --state-source (default: --repo) once and put back before every
run, and the JSON records which paths the source had and whether it was explicit, never its machine path. A warning
prints for missing paths: the census can then be blind. The PYTHONPATH the CALLER holds is unset for every run, because a
suite that is green only with it set is not green (T105).

The direct run that names a red suite's failing tests takes the environment the Studio's own runner gives every suite, not a
bare one (T112, B2 of Argus 2618 with Metis 677). The runner puts the Studio root and vault/tools on PYTHONPATH and sets
TROPO_ORIGIN and TROPO_TELEMETRY_ROOT; a direct run from the worktree root without them dies at import for every suite that
exec-loads a tool importing `lib.X` (test_index_integrity_6c538b6a and test_systemic_feed_pipeline_v184 at both ends), prints
no failing name, and reads as a gap that no change can cure. The environment is READ FROM EACH WORKTREE'S OWN RUNNER
(`_suite_env`), never retyped here; a commit whose runner will not give it up is reported on the row, and the row stays unproved.
The runner's second measurement is followed too: a script that exits 0 having printed no unittest count is measured under
`python3 -m pytest -q`, so a red suite the runner only found that way is captured under pytest here (`direct.harness`), and
its failing names are the FAILED/ERROR node ids of pytest's short summary.

--timeout is the time one suite may take, and the Studio's runner is told it (its own --timeout): the runner stops every suite
at its own 600 s otherwise, whatever this tool was told, so a reader that needs longer read TIMEOUT at both ends (f0153bf229e4).
This tool waits RUNNER_GRACE_SECONDS past it, so that the runner's own TIMEOUT row, with the tests it counted, is what comes back.

What it does NOT run: the mutate_* and acceptance_control_* harnesses that name a changed file. A test_*.py census cannot
see them, so they are listed under "harnesses" for the operator to run at both ends; they do not change the exit code.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "tropo-census/1"
SPEC = "f0154b0493ed"
RUNNER = "vault/tools/tropo-run-suites.py"
TESTS = "vault/tools/tests"
MIN_NAME = 6            # a shorter name is a word, not a file
#: Seconds the census waits past the limit it gave the runner: after its wait the runner measures a suite that exited 0 with
#: no count again under pytest (up to PYTEST_RETRY_SECONDS, 120, in tropo-run-suites.py) and then reports.
RUNNER_GRACE_SECONDS = 180

#: What a Studio generates and git ignores, which a fresh worktree does not carry: the vault index and its SQLite union,
#: the project tree, the nav tree, and the tool-run state under .tropo-studio. A reader suite that needs one is red in a
#: bare worktree for a reason that has nothing to do with the change, and red at BOTH ends in the same way it reads as
#: "identical": a blind pass (T106 measured it: a census tree without the generated index gave three false reds). The
#: census snapshots these from the selected state source once and puts them back before EVERY run, because a suite rewrites them.
GENERATED_STATE = (".tropo-studio/dirty-counter.json", ".tropo-studio/event-writer-instance.json",
                   ".tropo-studio/gardener-wall-clock.json", ".tropo-studio/locks", ".tropo-studio/shards",
                   "00-tropo-nav", "vault/00-archive-index.jsonl", "vault/00-index.jsonl", "vault/00-index.sqlite",
                   "vault/00-project-tree.jsonl")
_SNAPSHOT = None        # the snapshot clean() puts back; set by census() for the length of one census


def snapshot_generated(source_root, dest):
    """Copy the generated state that exists under source_root into dest. Returns {path: whether the source has it}."""
    present = {}
    for rel in GENERATED_STATE:
        src = Path(source_root) / rel
        present[rel] = src.exists()
        if src.is_dir():
            shutil.copytree(src, Path(dest) / rel, symlinks=True)
        elif src.is_file():
            (Path(dest) / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, Path(dest) / rel)
    return present


def seed_generated(snapshot, worktree):
    """Make the worktree's generated state exactly the snapshot's: what the snapshot lacks is removed (so both ends are
    alike), what it holds is copied over whatever a previous suite left."""
    for rel in GENERATED_STATE:
        target, src = Path(worktree) / rel, Path(snapshot) / rel
        if target.is_symlink() or target.is_file():
            target.unlink()
        elif target.is_dir():
            shutil.rmtree(target)
        if src.is_dir():
            shutil.copytree(src, target, symlinks=True)
        elif src.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)


def git(repo, *args, check=True):
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError("git {} failed in {}: {}".format(" ".join(args), repo, proc.stderr.strip()[:300]))
    return proc


#: Crew evidence: what the crew writes ABOUT its work (a workspace, a transfer letter, a board render, a run journal, the
#: event streams, the tool-call log). No test reads these paths, and their bare basenames (report.md, control.log,
#: result.json, README.md) are common words: a suite that mentioned one read as a reader of every landing that carried
#: one (f015251568b4: 76 of the 123 reruns at the cutover's V gate, most of an hour of both heavy slots). Only the WHOLE
#: path of such a file is a name, so a test that really names it still reads it.
EVIDENCE = re.compile(r"^(?:agents/[^/]+/(?:\.tropo-capsule/workspace|transfers)/|boards/|playbook-runs/|vault/events/"
                      r"|\.tropo-studio/tool-log/)")


def names_of(path):
    p = Path(path)
    found = {path} if EVIDENCE.match(path) else {path, p.name, p.stem, p.stem.replace("-", "_")}
    return {n for n in found if len(n) >= MIN_NAME}


def _names_word(text, name):
    """True when `name` occurs in `text` with no word character (Unicode `\\w`: a letter, digit or underscore) or hyphen on
    either side. The same rule the alternation regex `(?<![\\w-])name(?![\\w-])` applied, by str.find: that regex, one per
    changed file over every test text, did not finish in an hour over 559 changed files (f015251568b4)."""
    size, at = len(name), text.find(name)
    while at != -1:
        end = at + size
        before = text[at - 1] if at else ""
        after = text[end] if end < len(text) else ""
        if not ((before and (before.isalnum() or before in "_-")) or (after and (after.isalnum() or after in "_-"))):
            return True
        at = text.find(name, at + 1)
    return False


def changed_files(repo, parent, tip):
    out = git(repo, "diff", "--name-only", "{}..{}".format(parent, tip)).stdout
    return sorted(line for line in out.splitlines() if line.strip())


def find_readers(changed, tests):
    """tests: {file name: text}. Returns (suite stems that read a changed file, harness stems, changed files with no reader).
    A changed test is the change, not a reader of it."""
    readers, per, seen = {}, {}, {}
    for path in changed:
        if path.startswith(TESTS + "/"):
            continue
        hits = set()
        for found in names_of(path):
            if found not in seen:                    # one search per distinct name, whatever number of files share it
                seen[found] = {name for name, text in tests.items() if _names_word(text, found)}
            hits |= seen[found]
        per[path] = len(hits)
        for name in hits:
            readers.setdefault(Path(name).stem, set()).add(path)
    suites = sorted(stem for stem in readers if stem.startswith("test_"))
    harnesses = sorted(stem for stem in readers if not stem.startswith("test_"))
    return suites, harnesses, sorted(path for path, n in per.items() if n == 0)


def failing_tests(output):
    """The FAIL:/ERROR: lines of unittest's output, as a sorted list (the whole set, not the first)."""
    return sorted({line.strip() for line in output.splitlines() if line.startswith(("FAIL: ", "ERROR: "))})


PYTEST_SUMMARY_MARK = "short test summary info"
#: pytest -q ends on one line: "3 failed, 2 passed, 1 skipped, 1 error in 0.02s".
PYTEST_FOOTER = re.compile(r"(?:\A|\n)(\d+ [a-z]+(?:, \d+ [a-z]+)*) in [0-9.]+s(?: \([0-9:]+\))?\s*\Z")
#: What the Studio's runner counts as a test in that line (tropo-run-suites `_PYTEST_N`); the rest it does not.
PYTEST_COUNTED = ("passed", "failed", "error", "errors", "xfailed", "xpassed")
PYTEST_UNCOUNTED = ("skipped", "warning", "warnings", "deselected")


def pytest_node_id(text):
    """The node id of a short-summary line's tail ("<node id> - <message>"): the text up to the first ' - ' that is
    outside square brackets, because a parameter id may hold one (test_param[x - y])."""
    depth = 0
    for index, char in enumerate(text):
        if char == "[":
            depth += 1
        elif char == "]":
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(" - ", index):
            return text[:index]
    return text.rstrip()


def failing_pytest(output):
    """FAILED/ERROR node ids from pytest's short test summary, sorted, with multiplicity and WITHOUT the message (it is
    cut to the terminal width and may hold a path that differs between two worktrees). Only the summary section is
    read: a test that prints a line starting 'FAILED ' is not a failure."""
    marker = output.find(PYTEST_SUMMARY_MARK)
    if marker < 0:
        return []
    names = []
    for line in output[marker:].splitlines()[1:]:
        if line.startswith(("FAILED ", "ERROR ")):
            kind, _, tail = line.partition(" ")
            names.append(kind + " " + pytest_node_id(tail))
    return sorted(names)


def failing_of(direct):
    """The failing set of one direct run, read the way its harness writes it."""
    if direct.get("harness") == "pytest":
        return failing_pytest(direct.get("stdout", "") + direct.get("stderr", ""))
    return failing_tests(direct.get("stderr", "") + direct.get("stdout", ""))


def complete_pytest_evidence(row, direct):
    """Completed pytest bytes: exit 1, the footer, a test count equal to the runner's, and a FAILED/ERROR name for every
    failure and error the footer counts (a missing or extra name is an incomplete read, never an equal one)."""
    output = direct.get("stdout", "") + direct.get("stderr", "")
    footer = PYTEST_FOOTER.search(output)
    if not footer:
        return False
    counts = {}
    for item in footer.group(1).split(", "):
        number, word = item.split(" ")
        if word in counts or word not in PYTEST_COUNTED + PYTEST_UNCOUNTED:
            return False
        counts[word] = int(number)
    tests = sum(counts.get(word, 0) for word in PYTEST_COUNTED)
    lines = failing_pytest(output)
    return (tests > 0 and tests == row.get("tests") and bool(lines) and lines == row.get("failing")
            and sum(line.startswith("FAILED ") for line in lines) == counts.get("failed", 0)
            and sum(line.startswith("ERROR ") for line in lines) == counts.get("error", 0) + counts.get("errors", 0))


def comparison_failures(lines):
    """Ignore only minted projection filenames in unittest subtest parameters; keep multiplicity.

    Raw lines stay in `failing`. Test names, classes and all other parameter values remain significant.
    """
    label = re.compile(r"^(?:FAIL|ERROR): \S+ \([^\n()]+\) (\([^\n]*\))$")
    # Consume other quoted values whole: text resembling a parameter INSIDE a semantic value is not a parameter.
    projection = re.compile(r"(?P<projection>(?<=[(,]) ?projection='[0-9a-f]{12}\.md'(?=[,)]))"
                            r"|'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"")
    normalized = []
    for line in lines:
        match = label.fullmatch(line)
        if match:
            line = line[:match.start(1)] + projection.sub(
                lambda m: re.sub(r"[0-9a-f]{12}(?=\.md')", "<12-hex>", m.group())
                if m.group("projection") else m.group(), match.group(1))
        normalized.append(line)
    return sorted(normalized)


def complete_failure_evidence(row):
    """Require actual completed direct-run bytes, a unittest footer (or, for a `harness: pytest` capture, a pytest footer)
    and every reported failure header.

    Old rows without direct evidence remain readable, but cannot establish identical RED results.
    """
    direct = row.get("direct", {})
    if direct.get("returncode") != 1 or direct.get("timed_out") is not False:
        return False
    if direct.get("harness") == "pytest":
        return complete_pytest_evidence(row, direct)
    stderr, stdout = direct.get("stderr", ""), direct.get("stdout", "")
    footer = re.search(r"\nRan (\d+) tests? in [^\n]+\n\nFAILED \(([^\n]+)\)\s*\Z", stderr)
    if not footer or int(footer.group(1)) <= 0 or int(footer.group(1)) != row.get("tests"):
        return False
    counts = {}
    for item in footer.group(2).split(", "):
        match = re.fullmatch(r"(failures|errors|skipped|expected failures|unexpected successes)=(\d+)", item)
        if not match or match.group(1) in counts:
            return False
        counts[match.group(1)] = int(match.group(2))
    lines = failing_tests(stderr + stdout)
    return (bool(lines) and lines == row.get("failing") and not counts.get("unexpected successes", 0)
            and sum(line.startswith("FAIL: ") for line in lines) == counts.get("failures", 0)
            and sum(line.startswith("ERROR: ") for line in lines) == counts.get("errors", 0))


def verdict(tip, parent):
    """green, identical or differs. `parent` is None when the suite was green at the tip and so not run there."""
    if tip["status"] == "green":
        return "green"
    if parent is None:
        return "differs"
    if (tip["status"] == parent["status"] == "RED"
            and complete_failure_evidence(tip) and complete_failure_evidence(parent)
            and comparison_failures(tip["failing"]) == comparison_failures(parent["failing"])):
        return "identical"
    # EMPTY, TIMEOUT, NO-MATCH, malformed output and incomplete RED evidence are unproved.
    # Preserve the schema's three verdicts: `differs` includes inability to prove equivalence.
    return "differs"


def clean(worktree):
    git(worktree, "restore", "-q", "--worktree", ".", check=False)
    git(worktree, "clean", "-fdq", check=False)           # does not touch what git ignores: the generated state is next
    if _SNAPSHOT is not None:
        seed_generated(_SNAPSHOT, worktree)


def clean_env():
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return env


class RunnerEnvUnavailable(Exception):
    """A commit's own runner would not say what environment it gives a suite."""


#: Prints the environment the worktree's own runner gives every suite: its `_suite_env()`, read, not retyped.
ENV_PROBE = ("import importlib.util, json, sys\n"
             "spec = importlib.util.spec_from_file_location('tropo_run_suites', sys.argv[1])\n"
             "mod = importlib.util.module_from_spec(spec)\n"
             "sys.modules[spec.name] = mod\n"
             "spec.loader.exec_module(mod)\n"
             "sys.stdout.write(json.dumps(mod._suite_env()))\n")
_RUNNER_ENV = {}        # str(worktree) -> (that worktree's runner environment, the telemetry folder it was given)


def runner_env(worktree):
    """The environment the worktree's own tropo-run-suites gives a suite (the Studio root and vault/tools on PYTHONPATH,
    TROPO_ORIGIN, a telemetry root outside the Studio), read once per worktree. The caller's PYTHONPATH is dropped first,
    so what comes back is the runner's alone. The runner makes its telemetry folder with mkdtemp: point that at a folder
    this census owns (release_runner_env removes it), then put TMPDIR back as it was, because the runner leaves a suite's
    TMPDIR alone."""
    key = str(Path(worktree))
    if key not in _RUNNER_ENV:
        base = clean_env()
        owned = tempfile.mkdtemp(prefix="census-suite-telemetry-")
        try:
            proc = subprocess.run([sys.executable, "-B", "-c", ENV_PROBE, str(Path(worktree) / RUNNER)],
                                  cwd=str(worktree), capture_output=True, text=True, timeout=120,
                                  env=dict(base, TMPDIR=owned))
            if proc.returncode != 0:
                raise RunnerEnvUnavailable("exit {}: {}".format(proc.returncode, proc.stderr.strip()[-200:]))
            env = json.loads(proc.stdout)
            if not isinstance(env, dict) or not env.get("PYTHONPATH"):
                raise RunnerEnvUnavailable("no PYTHONPATH in what _suite_env returned")
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            shutil.rmtree(owned, ignore_errors=True)
            raise RunnerEnvUnavailable("{}: {}".format(type(exc).__name__, str(exc)[:200]))
        except RunnerEnvUnavailable:
            shutil.rmtree(owned, ignore_errors=True)
            raise
        if "TMPDIR" in base:
            env["TMPDIR"] = base["TMPDIR"]
        else:
            env.pop("TMPDIR", None)
        _RUNNER_ENV[key] = (env, owned)
    return dict(_RUNNER_ENV[key][0])


def release_runner_env():
    for _env, owned in _RUNNER_ENV.values():
        shutil.rmtree(owned, ignore_errors=True)
    _RUNNER_ENV.clear()


def capture(argv, worktree, timeout, env, harness):
    """One direct run with every byte kept. A timeout keeps the partial bytes and invents no FAIL line."""
    try:
        done = subprocess.run(argv, cwd=str(worktree), capture_output=True, text=True, timeout=timeout, env=env)
        return {"harness": harness, "returncode": done.returncode, "timed_out": False,
                "stdout": done.stdout, "stderr": done.stderr}
    except subprocess.TimeoutExpired as exc:
        # TimeoutExpired can carry bytes even with text=True.
        def text(value):
            return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else (value or "")
        return {"harness": harness, "returncode": None, "timed_out": True,
                "stdout": text(exc.stdout), "stderr": text(exc.stderr)}


def silent_script_run(direct):
    """The runner's own trigger for its second measurement: the script exited 0 and printed no unittest count."""
    return (direct["returncode"] == 0 and not direct["timed_out"]
            and not re.search(r"^Ran \d+ tests?\b", direct["stdout"] + direct["stderr"], re.MULTILINE))


def runner_argv(suite, timeout):
    """The Studio runner's command line for one reader suite. The census's per-suite timeout is the runner's own --timeout
    too (a whole number of seconds, at least 1, the type its flag takes): the runner stops every suite at its own 600 s
    otherwise (f0153bf229e4)."""
    return [sys.executable, "-B", RUNNER, "--json", "--include-environmental", "--include-slow",
            "--timeout", str(max(1, int(timeout))), "--filter", suite + ".py"]


def run_suite(worktree, suite, timeout):
    """One reader suite under the Studio's own runner, then (when RED) under unittest for the whole failing set."""
    clean(worktree)
    started = time.time()
    row = {"status": "NO-MATCH", "tests": None, "detail": ""}
    wait = timeout + RUNNER_GRACE_SECONDS
    try:
        proc = subprocess.run(runner_argv(suite, timeout), cwd=str(worktree), capture_output=True, text=True,
                              timeout=wait, env=clean_env())
        try:
            data = json.loads(proc.stdout)
            mine = [r for r in data.get("results", []) if r.get("suite") == suite + ".py"]
            if mine:
                row = {"status": mine[0].get("status", "NO-MATCH"), "tests": mine[0].get("tests"),
                       "detail": (mine[0].get("detail") or "")[:600]}
        except ValueError:
            row = {"status": "RUNNER-OUTPUT-NOT-JSON", "tests": None, "detail": (proc.stdout + proc.stderr)[-300:]}
    except subprocess.TimeoutExpired:
        row = {"status": "TIMEOUT", "tests": None, "detail": "runner did not finish in {}s".format(wait)}
    if row["status"] == "RED":
        clean(worktree)
        try:
            env = runner_env(worktree)
        except RunnerEnvUnavailable as exc:
            # No substitute environment: a direct run in another one would be a different run. The row stays unproved.
            row["failing"] = []
            row["detail"] = (row["detail"] + " | no direct capture: this commit's runner would not give its suite "
                             "environment ({})".format(exc))[:900]
        else:
            script = "{}/{}.py".format(TESTS, suite)
            direct = capture([sys.executable, "-B", script], worktree, timeout, env, "unittest")
            if silent_script_run(direct):
                # The runner found this suite red only by measuring it under pytest: capture it the same way.
                clean(worktree)
                direct = capture([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", script],
                                 worktree, timeout, dict(env, PYTHONDONTWRITEBYTECODE="1"), "pytest")
                direct["after_silent_script_run"] = True
            row["direct"] = direct
            row["failing"] = failing_of(direct)
    row["seconds"] = round(time.time() - started, 1)
    return row


def state_source_root(repo, state_source):
    """Select snapshot input independently of Git input; explicit sources must be readable directories."""
    root = Path(repo if state_source is None else state_source)
    if state_source is not None and (not root.is_dir() or not os.access(root, os.R_OK | os.X_OK)):
        raise ValueError("--state-source must name a readable directory")
    return root


def census(repo, tip, parent, timeout, only=None, runner=run_suite, log=print, *, state_source=None):
    global _SNAPSHOT
    repo = Path(repo)
    source = state_source_root(repo, state_source)
    tip_sha = git(repo, "rev-parse", "--verify", tip + "^{commit}").stdout.strip()
    parent_sha = git(repo, "rev-parse", "--verify", parent + "^{commit}").stdout.strip()
    scratch = Path(tempfile.mkdtemp(prefix="census-f0154b0493ed-"))
    trees = {"tip": scratch / "tip", "parent": scratch / "parent"}
    try:
        git(repo, "worktree", "add", "-q", "--detach", str(trees["tip"]), tip_sha)
        git(repo, "worktree", "add", "-q", "--detach", str(trees["parent"]), parent_sha)
        (scratch / "generated").mkdir()
        present = snapshot_generated(source, scratch / "generated")
        _SNAPSHOT = scratch / "generated"
        changed = changed_files(repo, parent_sha, tip_sha)
        tests = {p.name: p.read_text(encoding="utf-8", errors="replace")
                 for p in sorted((trees["tip"] / TESTS).glob("*.py"))}
        suites, harnesses, zero = find_readers(changed, tests)
        if only:
            unknown = [s for s in only if s not in suites]
            if unknown:
                raise SystemExit("not a reader of this change: {}".format(", ".join(unknown)))
            suites = [s for s in suites if s in only]
        rows = []
        for suite in suites:
            at_tip = runner(trees["tip"], suite, timeout)
            at_parent = None if at_tip["status"] == "green" else runner(trees["parent"], suite, timeout)
            rows.append({"suite": suite, "tip": at_tip, "parent": at_parent, "verdict": verdict(at_tip, at_parent)})
            log("{:<10} {}".format(rows[-1]["verdict"], suite))
        counts = {k: sum(1 for r in rows if r["verdict"] == k) for k in ("green", "identical", "differs")}
        return {"schema": SCHEMA, "spec": SPEC, "tip": tip_sha, "parent": parent_sha, "changed": changed,
                "zero_readers": zero, "harnesses": harnesses, "suites": rows,
                "generated_state": {"present": present, "state_source_explicit": state_source is not None},
                "summary": dict(counts, suites=len(rows)), "ok": counts["differs"] == 0}
    finally:
        _SNAPSHOT = None
        release_runner_env()
        for tree in trees.values():
            git(repo, "worktree", "remove", "--force", str(tree), check=False)
        shutil.rmtree(scratch, ignore_errors=True)
        git(repo, "worktree", "prune", check=False)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tip", required=True)
    ap.add_argument("--parent", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parents[3]))
    ap.add_argument("--state-source", help="read generated state from this Studio root (default: --repo)")
    ap.add_argument("--timeout", type=int, default=2400,
                    help="seconds per suite; the Studio's runner is given it as its own --timeout (default 2400)")
    ap.add_argument("--only", help="comma-separated reader suites to run (each must be a reader of the change)")
    ap.add_argument("--list", action="store_true", help="print the readers and exit without running anything")
    args = ap.parse_args(argv)
    try:
        state_source_root(args.repo, args.state_source)
    except ValueError as exc:
        ap.error(str(exc))
    only = [s.strip() for s in args.only.split(",") if s.strip()] if args.only else None
    if args.list:
        repo = Path(args.repo)
        changed = changed_files(repo, args.parent, args.tip)
        tests = {}
        for line in git(repo, "ls-tree", "-r", "--name-only", args.tip, TESTS).stdout.splitlines():
            if line.count("/") == TESTS.count("/") + 1 and line.endswith(".py"):
                tests[Path(line).name] = git(repo, "show", "{}:{}".format(args.tip, line)).stdout
        suites, harnesses, zero = find_readers(changed, tests)
        print(json.dumps({"changed": len(changed), "suites": suites, "harnesses": harnesses, "zero_readers": zero}, indent=1))
        return 0
    result = census(args.repo, args.tip, args.parent, args.timeout, only, state_source=args.state_source)
    Path(args.out).write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    summary = result["summary"]
    print("census: {} suites, {} green, {} identical to the parent, {} differ -> {}".format(
        summary["suites"], summary["green"], summary["identical"], summary["differs"], "OK" if result["ok"] else "NOT OK"))
    absent = sorted(rel for rel, there in result["generated_state"]["present"].items() if not there)
    if absent:
        print("WARNING: {} of {} generated-state paths are absent under {}: {}. A reader suite that needs one is red at both "
              "ends and reads as identical, which proves nothing; run the census from a Studio that has them (the vault "
              "index, the nav tree).".format(len(absent), len(GENERATED_STATE),
                                           "--state-source" if args.state_source is not None else "--repo",
                                           ", ".join(absent)))
    if result["harnesses"]:
        print("harnesses naming a changed file (not run here; run each at both ends): " + ", ".join(result["harnesses"]))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
