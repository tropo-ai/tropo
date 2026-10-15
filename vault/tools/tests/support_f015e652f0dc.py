"""Test support for ERM B1 (f015e652f0dc) and its dependency f015f273c38c.

Two things live here, shared by test_person_checks_f015e652f0dc.py and
test_capsule_version_tolerance_f015f273c38c.py:

ScratchStudio: a throwaway Studio built from THIS tree (its .tropo/, its tools and lib,
its capsules and templates), with a fixture studio identity and a real index. Every tool
a test runs is the scratch copy, so a control that mutates the staged tree is what the
scratch Studio runs.

Staged controls. A control removes ONE mechanism and shows that the test class naming it
goes red. It never touches the real tree:

  1. the COMMITTED tip is staged in a throwaway detached worktree (commit first:
     uncommitted edits are not tested);
  2. the named test class is run there UNMUTATED and must be green, or the control
     refuses (`CONTROL REFUSED`, exit 2);
  3. each edit is applied by exact anchor, which must match exactly once and must
     change the file, or the control refuses (`CONTROL DID NOT APPLY`, exit 2);
  4. `CONTROL APPLIED: <name>` is printed, and the class is run again.

Exit codes, in the convention tropo-verify reads (f0152c17aaf0):
  1  CAUGHT: the class failed BY ASSERTION with the mechanism removed (the expected verdict)
  0  MISSED: the class stayed green with the mechanism removed
  2  the control could not aim, or the class errored rather than failed by assertion

The child environment is stripped of GIT_* and TROPO_*.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parents[2]

FIXTURE_IDENTITY = (
    "---\nstudio_id: beef0000\nmint_prefix: beef\ncreated: '2026-10-04'\nminted_by: fixture\n"
    "hq_registered: false\nschema_version: 1\nentity_name: person-checks-fixture-studio\n---\n"
)


class ScratchStudio:
    """A throwaway Studio copied from ROOT: .tropo/, vault/tools (scripts and lib, never
    tests), vault/capsules with its templates and registry, an empty vault/files, a fixture
    studio identity, and an index built by the scratch copy of tropo-rebuild-index."""

    def __init__(self, prefix: str = "person-checks-", *, strict: bool = True) -> None:
        """strict=False records a refused first index rebuild in `bootstrap` instead of
        raising, so a test can assert on it (a raise in setUpClass is an error, never a
        failure by assertion, and a control needs the latter)."""
        self.strict = strict
        self.bootstrap: subprocess.CompletedProcess | None = None
        self._temp = tempfile.TemporaryDirectory(prefix=prefix)
        self.base = Path(self._temp.name).resolve()
        self.root = self.base / "studio"
        self.telemetry = self.base / "telemetry"
        shutil.copytree(ROOT / ".tropo", self.root / ".tropo",
                        ignore=shutil.ignore_patterns("cache", "__pycache__"))
        tools = self.root / "vault" / "tools"
        tools.mkdir(parents=True)
        for script in (ROOT / "vault" / "tools").glob("*.py"):
            shutil.copy2(script, tools / script.name)
        shutil.copytree(ROOT / "vault" / "tools" / "lib", tools / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "vault" / "capsules", self.root / "vault" / "capsules",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self.root / "vault" / "files").mkdir(parents=True)
        (self.root / ".tropo" / "studio-identity.md").write_text(FIXTURE_IDENTITY, encoding="utf-8")
        if strict:
            self.rebuild_index()
        else:
            self.bootstrap = self.run("vault/tools/tropo-rebuild-index.py", "--apply", "--vault-path", ".")

    def env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
        env["TROPO_TELEMETRY_ROOT"] = str(self.telemetry)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.pop("PYTHONPATH", None)
        return env

    def run(self, *args: str, timeout: int = 900) -> subprocess.CompletedProcess:
        """Run one of the scratch Studio's own tools, from its root."""
        return subprocess.run([sys.executable, *args], cwd=self.root, env=self.env(),
                              capture_output=True, text=True, timeout=timeout)

    def rebuild_index(self) -> None:
        proc = self.run("vault/tools/tropo-rebuild-index.py", "--apply", "--vault-path", ".")
        if proc.returncode != 0:
            raise AssertionError(f"scratch index rebuild failed ({proc.returncode}): "
                                 f"{(proc.stdout + proc.stderr)[-1500:]}")

    def write_record(self, name: str, text: str) -> Path:
        path = self.root / "vault" / "files" / name
        path.write_text(text, encoding="utf-8")
        return path

    def close(self) -> None:
        self._temp.cleanup()


def _child_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    return env


def _run_class(staged: Path, test_rel: str, test_class: str) -> tuple[str, int, str]:
    proc = subprocess.run(
        [sys.executable, "-B", str(staged / test_rel), test_class, "-v"],
        cwd=staged, capture_output=True, text=True, env=_child_env(), timeout=3600,
    )
    out = proc.stdout + proc.stderr
    ran = re.search(r"^Ran (\d+) test", out, re.MULTILINE)
    if proc.returncode == 0:
        verdict = "passed"
    elif re.search(r"^FAILED \((?:failures=\d+)\)$", out, re.MULTILINE):
        verdict = "assertion"
    elif re.search(r"^FAILED \(failures=\d+, errors=\d+\)$", out, re.MULTILINE):
        verdict = "mixed"
    else:
        verdict = "error"
    return verdict, int(ran.group(1)) if ran else 0, out


def run_staged_control(name: str, test_rel: str, test_class: str,
                       edits: list[tuple[str, str, str]]) -> int:
    """Stage HEAD, prove `test_class` green, apply `edits`, prove it red by assertion."""
    committed = subprocess.run(
        ["git", "-C", str(ROOT), "cat-file", "-e", f"HEAD:{test_rel}"],
        capture_output=True, env=_child_env(),
    )
    if committed.returncode != 0:
        print(f"CONTROL REFUSED: {test_rel} is not committed at HEAD; commit before running a control")
        return 2
    tmp = Path(tempfile.mkdtemp(prefix=f"b1-control-{name}-"))
    staged = tmp / "wt"
    try:
        subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "-q", "--detach", str(staged), "HEAD"],
                       check=True, env=_child_env(), capture_output=True)
        verdict, ran, out = _run_class(staged, test_rel, test_class)
        if verdict != "passed" or ran == 0:
            print(f"CONTROL REFUSED: {test_class} is not green unmutated ({verdict}, ran {ran})")
            print(out[-1500:])
            return 2
        print(f"baseline: {test_class} green unmutated, ran {ran}")
        for rel, anchor, replacement in edits:
            path = staged / rel
            text = path.read_text(encoding="utf-8")
            hits = text.count(anchor)
            if hits != 1:
                print(f"CONTROL DID NOT APPLY: {name}: anchor found {hits} times in {rel}")
                return 2
            mutated = text.replace(anchor, replacement)
            if mutated == text:
                print(f"CONTROL DID NOT APPLY: {name}: the edit left {rel} unchanged")
                return 2
            path.write_text(mutated, encoding="utf-8")
            if path.read_text(encoding="utf-8") != mutated:
                print(f"CONTROL DID NOT APPLY: {name}: {rel} does not hold the mutation after writing")
                return 2
        print(f"CONTROL APPLIED: {name}: " + ", ".join(sorted({rel for rel, _a, _r in edits})))
        verdict, ran, out = _run_class(staged, test_rel, test_class)
        print(out[-4000:])
        if ran == 0:
            print(f"ERROR {name}: no test ran under the mutation")
            return 2
        if verdict == "passed":
            print(f"MISSED {name}: {test_class} stayed green with the mechanism removed")
            return 0
        if verdict != "assertion":
            print(f"ERROR {name}: {test_class} went {verdict}, not red by assertion alone")
            return 2
        failures = re.findall(r"^FAIL: (\S+)", out, re.MULTILINE)
        first = next((line for line in out.splitlines() if line.startswith("AssertionError")), "AssertionError")
        print(f"CAUGHT {name}: {len(failures)} assertion failure(s) in {test_class}: {', '.join(failures)}")
        print(f"  first: {first[:240]}")
        return 1
    finally:
        subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(staged)],
                       capture_output=True, env=_child_env())
        shutil.rmtree(tmp, ignore_errors=True)


def control_main(argv: list[str], controls: dict, test_rel: str) -> int | None:
    """Handle `--control NAME` / `--list-controls` for a test file; None when absent."""
    if "--list-controls" in argv:
        for name, (cls, _edits, why) in sorted(controls.items()):
            print(f"{name}: {cls} -- {why}")
        return 0
    if "--control" not in argv:
        return None
    idx = argv.index("--control")
    if idx + 1 >= len(argv) or argv[idx + 1] not in controls:
        print(f"CONTROL REFUSED: name one of {sorted(controls)}")
        return 2
    name = argv[idx + 1]
    cls, edits, why = controls[name]
    print(f"control {name}: {why}")
    return run_staged_control(name, test_rel, cls, edits)
