"""Git environment containment for test fixtures — the shared seam.

THE INCIDENT, 2026-09-02 ~22:20 local. A fixture ran `git init` with `cwd=<temp>`
and `env=None`, so it inherited the caller's environment. A sub-agent shell had
`GIT_DIR` set. **cwd does not win over GIT_DIR**: git re-initialised the REAL
argo-os repository as BARE, and the `config` calls that followed landed in
argo-os/.git/config — core.bare=true, core.hooksPath pointed at a temp directory
that was about to be deleted. Three agents lost their working tree at once.

talos-t61 cured exactly one fixture (test_distiller_orient.py) and left the
mechanics as a template with the instruction not to hand-patch the rest. This
module is that template, extracted once so every fixture can share it.

Two rules, and the second is the one that makes this containment rather than
hygiene:

1. Every inherited `GIT_*` variable is stripped. A fixture's git must be told
   where it operates, never inherit it.
2. The REDIRECT variables are refused **even when a caller passes them
   explicitly**. Identity and date variables may be set deliberately; the nine
   below point git at a different repository, and no fixture has a legitimate
   reason to set one. This is strictly stronger than scrubbing inheritance,
   because the incident's shape is "something upstream set GIT_DIR" and an
   explicit pass-through would reopen it.

Use `git_run` rather than calling subprocess directly — it also pins the
repository with `-C`, which is belt to the scrubbed environment's braces.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

#: The GIT_* variables that REDIRECT git at another repository. Refused whether
#: inherited OR passed explicitly. Every other GIT_* variable (dates, identity)
#: is inherited-scrubbed but may be set deliberately by a caller.
GIT_REDIRECT_VARS = frozenset({
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_CEILING_DIRECTORIES",
    "GIT_DISCOVERY_ACROSS_FILESYSTEM",
})


def scrubbed_env(env: dict | None = None) -> dict:
    """The caller's environment with every GIT_* removed, `env` applied as an OVERLAY.

    A caller's `env` is a set of additions, not a replacement: the process
    environment minus GIT_* is the base, so a fixture does not have to rebuild
    PATH to set GIT_AUTHOR_DATE. Redirect variables in `env` are dropped, not
    honoured — see this module's docstring.
    """
    source = os.environ
    scrubbed = {k: v for k, v in source.items() if not k.startswith("GIT_")}
    scrubbed["GIT_OPTIONAL_LOCKS"] = "0"
    for key, value in (env or {}).items():
        if key in GIT_REDIRECT_VARS:
            continue  # never, not even explicitly — this is the incident
        if key.startswith("GIT_") or key not in source:
            scrubbed[key] = value
    # The tool-call log (f0159d2e3913 AC4): a fixture that runs a Studio tool must
    # never append to the working Studio's log. Carry the caller's values, or a
    # fresh temp root and origin `test` when there are none.
    if not scrubbed.get("TROPO_TELEMETRY_ROOT"):
        scrubbed["TROPO_TELEMETRY_ROOT"] = _telemetry_root()
    if not scrubbed.get("TROPO_ORIGIN"):
        scrubbed["TROPO_ORIGIN"] = "test"
    return scrubbed


def _tool_log():
    """lib/tool_log.py, the one home of Rule 16's paths (f015a5837208). Every importer of
    this module already has vault/tools on sys.path; a standalone import adds this
    Studio's own, and only then."""
    try:
        from lib import tool_log
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from lib import tool_log
    return tool_log


#: What every wrapped tool call may write in a Studio (events capsule Rule 16, the
#: tool-call log): the log's subtree, and the machine id it is named by. READ from its
#: one home, lib/tool_log.py, never retyped (Argus A195 evt 1450). A fixture's "the tool
#: changed nothing" invariant excludes exactly these two, through without_observational,
#: and nothing else.
OBSERVATIONAL_PATHS = _tool_log().OBSERVATIONAL_PATHS


def _observational(rel: str) -> bool:
    return _tool_log().is_observational(rel)


def without_observational(paths_or_mapping):
    """The same mapping (path -> anything) or list of paths, minus the tool-call log's
    observational paths. Paths are Studio-relative and POSIX."""
    if isinstance(paths_or_mapping, dict):
        return {k: v for k, v in paths_or_mapping.items() if not _observational(k)}
    return [p for p in paths_or_mapping if not _observational(p)]


_TELEMETRY_ROOT: list = []


def _telemetry_root() -> str:
    """One fresh temp directory per process."""
    if not _TELEMETRY_ROOT:
        import tempfile
        _TELEMETRY_ROOT.append(tempfile.mkdtemp(prefix="tropo-git-env-telemetry-"))
    return _TELEMETRY_ROOT[0]


def child_env_keeping_telemetry(strip=("GIT_",), drop=(), base=None) -> dict:
    """A fixture's child environment: `base` (the process environment by default) minus
    every key starting with a prefix in `strip` and every key in `drop`, with the tool-call
    log's telemetry pair ALWAYS carried, or supplied as scrubbed_env() supplies it.
    (Not test_tool_run_telemetry's module-local child_env, which strips the pair on
    purpose: those tests exercise the log's writer and name its root themselves.)

    A fixture strips TROPO_* to hide the harness's session binding from the tool under
    test. Before this helper that also stripped TROPO_TELEMETRY_ROOT and TROPO_ORIGIN, and
    a real tool, which logs into the Studio its FILE lives in whatever --root it is given,
    wrote the fixture's calls into the real tree's tool log as origin `interactive`: a
    capture read them as unknown writes, and on the primary tree the telemetry
    observation week would count them as real use (f015a5837208, Argus A195 evt 1450
    ruling 4). The one helper for every such site, not one comprehension per site."""
    source = os.environ if base is None else base
    env = {k: v for k, v in source.items() if not k.startswith(tuple(strip)) and k not in drop}
    env["TROPO_TELEMETRY_ROOT"] = source.get("TROPO_TELEMETRY_ROOT") or _telemetry_root()
    env["TROPO_ORIGIN"] = source.get("TROPO_ORIGIN") or "test"
    return env


def git_run(
    *args: str,
    cwd: str | os.PathLike,
    env: dict | None = None,
    check: bool = True,
    capture_output: bool = True,
    text: bool = True,
    timeout: int = 60,
    **kwargs,
) -> subprocess.CompletedProcess:
    """Run git contained: `-C cwd` for the repository, a scrubbed environment.

    `-C` is deliberate redundancy. The scrubbed environment already removes the
    variables that beat cwd; pinning the repository on the command line means a
    future edit that weakens the scrub still cannot silently retarget the call.
    """
    root = Path(cwd)
    return subprocess.run(
        ["git", "-C", str(root), *args],
        env=scrubbed_env(env),
        check=check,
        capture_output=capture_output,
        text=text,
        timeout=timeout,
        **kwargs,
    )


def repository_state(root: str | os.PathLike) -> tuple:
    """What a test must never change in a real repository it runs a shell in: whether the
    repository is shallow, the exact shallow boundaries, and its config.

    THE INCIDENT, 2026-09-27 (f0159ebc3e7b). A lane test ran a workflow step's own shell with
    cwd = the real checkout, and that step does `git fetch --depth 1`, which writes
    .git/shallow even into a repository holding its full history. The primary lost sight of
    about 82% of its history, and `git clone --reference <primary>` began refusing.

    Read from the COMMON git directory, so a guard run in a worktree sees the shallow file
    and config it shares with the main checkout. Not a repository (a shipped box) reads as
    one stable value, so a guard there compares equal instead of failing on git's absence.
    """
    common = git_run("rev-parse", "--git-common-dir", cwd=root, check=False)
    if common.returncode != 0:
        return ("not-a-repository", None, None)
    common_dir = Path(common.stdout.strip())
    if not common_dir.is_absolute():
        common_dir = (Path(root) / common_dir).resolve()
    shallow = common_dir / "shallow"
    config = common_dir / "config"
    return (git_run("rev-parse", "--is-shallow-repository", cwd=root, check=False).stdout.strip(),
            shallow.read_bytes() if shallow.is_file() else None,
            config.read_bytes() if config.is_file() else None)


def init_repo(root: str | os.PathLike, *, name: str = "Fixture",
              email: str = "fixture@example.invalid") -> Path:
    """A fresh repository at `root`, contained, with signing and hooks disabled.

    Hooks are pointed at a directory inside the fixture so a developer's global
    core.hooksPath cannot run against fixture commits.
    """
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    git_run("init", cwd=root)
    git_run("config", "user.name", name, cwd=root)
    git_run("config", "user.email", email, cwd=root)
    git_run("config", "commit.gpgSign", "false", cwd=root)
    hooks = root / ".fixture-hooks"
    hooks.mkdir(exist_ok=True)
    git_run("config", "core.hooksPath", str(hooks), cwd=root)
    git_run("branch", "-M", "main", cwd=root)
    return root
