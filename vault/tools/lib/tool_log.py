"""tool_log: the tool-call log. A begin and an end line per call (dev-spec f0159d2e3913).

Every wrapped Studio tool (lib/tool_run.py) appends one `begin` line before its
main() and one `end` line after, to its agent session's own shard. A bound session
also gets one `session` line (tropo-compact-continue.py --bind-session). Nothing
else is written, and the agent is joined at READ time from the session lines, so
the tool path resolves no identity.

WHERE. `$TROPO_TELEMETRY_ROOT/tool-log/` when that variable is set, else
`<studio>/.tropo-studio/tool-log/`, where <studio> is the Studio the tool file
belongs to. Under it, one directory per machine, named by lib/clone_instance.py,
and in it `<harness>-<session id>.jsonl`, or `unbound-<YYYY-MM>.jsonl` when the
harness gives no session id. The folder is tracked in git, so shards travel
between machines with ordinary commits (carry_paths, used by tropo-commit.py and
the retirement close), and it never ships (lib/package_state_exclusions.py).

THE MACHINE ID (machine_id). Capture is automatic: a Studio with no clone id gets one
from the canonical load_or_create on its first call. An id that is present but
invalid is never regenerated or repaired: no line, a counter. Only a TEST run
(TROPO_ORIGIN=test under TROPO_TELEMETRY_ROOT) leaves the Studio tree untouched: an
absent id there is the literal folder `redirected`. Any other redirected run names its
machine exactly as live mode does, so two real Studios never share a folder.

WHAT A LINE MAY HOLD is fixed by _KEYS and _SHAPES: exact keys, one shape per
value. A line that fails the screen is not written; a session or run id that
fails, or that starts with a credential prefix from the telemetry registry
(compared case-insensitively), is written as null. No argv, output, paths, free
text or other environment values ever reach a line.

INERT BY CONSTRUCTION. _append is the only function that writes, and everything
that can fail on the way to a write (resolving the clone id, reading the
credential prefixes, the write itself) runs inside its one broad handler. A
failure is counted in process and swallowed: the log never changes a tool's exit,
output or return.

IMPORT COST IS THE AC9 BUDGET. This module and lib/clone_instance.py are imported
by every wrapped tool on every run, so they import only os, time, json and re.
lib/governed_path.py is imported lazily and only for a loop run's run id.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import clone_instance

ROOT_ENV = "TROPO_TELEMETRY_ROOT"
LOG_REL = Path(".tropo-studio") / "tool-log"
REGISTRY_REL = Path("vault") / "schema" / "tool-telemetry-registry.json"

#: Rule 16 (events capsule): what every wrapped tool call may write in a Studio, as
#: Studio-relative POSIX paths, a trailing "/" meaning the whole subtree: this log's
#: folder and the machine id it is named by. The ONE declared home, derived from the
#: two constants the writer itself uses (Argus A195 evt 1450, f015a5837208):
#: tests/git_env.py OBSERVATIONAL_PATHS and lib/suite_capture.py GENERATED_PATHS read it.
OBSERVATIONAL_PATHS = (LOG_REL.as_posix() + "/", clone_instance.WRITER_INSTANCE_REL.as_posix())


def is_observational(rel) -> bool:
    """True for a Studio-relative path that a wrapped tool call's Rule-16 write may create."""
    rel = str(rel).replace("\\", "/")
    return any(rel.startswith(p) if p.endswith("/") else rel == p for p in OBSERVATIONAL_PATHS)
MAX_LINE = 4096

_STUDIO = Path(__file__).resolve().parents[3]

HARNESSES = ("claude", "codex", "unknown")
ORIGINS = ("interactive", "test", "loop", "hook")
OUTCOMES = ("succeeded", "failed", "interrupted")

_CALL = re.compile(r"[0-9a-f]{32}")
_TOOL = re.compile(r"[A-Za-z0-9_.-]{1,96}\.py")
_SESS = re.compile(r"[A-Za-z0-9-]{1,64}")
_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_REASON = re.compile(r"[a-z][a-z0-9-]{0,39}")
# The same patterns lib/lifecycle_target.py applies to an agent slug and a generation.
_AGENT = re.compile(r"[a-z][a-z0-9_-]*")
_GENERATION = re.compile(r"[A-Za-z]+[0-9]+")

#: kind -> (required keys, optional keys). Exactly these; nothing else is written.
_KEYS = {
    "begin": (frozenset({"k", "v", "i", "tool", "sess", "harness", "origin", "at"}),
              frozenset({"parent", "run"})),
    # `reason`: why the call ended, as the tool names it (tool_run.set_reason), a code, never
    # free text. Optional under v=1 (f015c532bd56 item 4, argus-a204's ruling (a)): the reader
    # and the writer arrive in one pull, so no reader meets the key before it knows it.
    "end": (frozenset({"k", "v", "i", "out", "exit", "ms", "at"}), frozenset({"reason"})),
    "session": (frozenset({"k", "v", "sess", "harness", "agent", "generation", "at"}), frozenset()),
}


def _int(value) -> bool:
    return type(value) is int


_SHAPES = {
    "v": lambda x: _int(x) and x == 1,
    "i": lambda x: isinstance(x, str) and bool(_CALL.fullmatch(x)),
    "parent": lambda x: isinstance(x, str) and bool(_CALL.fullmatch(x)),
    "tool": lambda x: isinstance(x, str) and bool(_TOOL.fullmatch(x)),
    "sess": lambda x: x is None or (isinstance(x, str) and bool(_SESS.fullmatch(x))),
    "run": lambda x: x is None or _governed_uid(x),
    "harness": lambda x: x in HARNESSES,
    "origin": lambda x: x in ORIGINS,
    "out": lambda x: x in OUTCOMES,
    "exit": lambda x: x is None or _int(x),
    "ms": lambda x: _int(x) and x >= 0,
    "at": lambda x: isinstance(x, str) and bool(_AT.fullmatch(x)),
    "agent": lambda x: isinstance(x, str) and bool(_AGENT.fullmatch(x)),
    "generation": lambda x: isinstance(x, str) and bool(_GENERATION.fullmatch(x)),
    "reason": lambda x: isinstance(x, str) and bool(_REASON.fullmatch(x)),
}

#: Counted in process only. A log that cannot be written must not print.
_COUNTERS = {"written": 0, "screened_out": 0, "invalid_identity": 0, "failed": 0}
_PREFIXES: list = []


def counters() -> dict:
    return dict(_COUNTERS)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _governed_uid(value) -> bool:
    if not isinstance(value, str):
        return False
    from . import governed_path
    return governed_path.is_governed_uid_shape(value)


def _prefixes():
    """The registry's credential_token_prefixes, lowercased; None when unreadable."""
    if not _PREFIXES:
        try:
            data = json.loads((_STUDIO / REGISTRY_REL).read_text(encoding="utf-8"))
            _PREFIXES.append([str(p).lower() for p in data["credential_token_prefixes"]])
        except (OSError, ValueError, KeyError, TypeError):
            _PREFIXES.append(None)
    return _PREFIXES[0]


def _safe_id(value, *, run=False):
    """`value` if it has its field's shape and no credential prefix, else None."""
    if not isinstance(value, str):
        return None
    if not (_governed_uid(value) if run else _SESS.fullmatch(value)):
        return None
    prefixes = _prefixes()
    if prefixes is None:
        return None
    lowered = value.lower()
    return None if any(lowered.startswith(p) for p in prefixes) else value


def session_key(env=None) -> tuple:
    """(harness, session id or None). The one function the writer and the report share."""
    env = os.environ if env is None else env
    if env.get("TROPO_BOOT_READ_HARNESS") == "claude":
        return "claude", _safe_id(env.get("TROPO_BOOT_READ_SESSION_ID"))
    codex = env.get("CODEX_THREAD_ID") or env.get("CODEX_SESSION_ID")
    if codex:
        return "codex", _safe_id(codex)
    return "unknown", None


def origin(env=None) -> str:
    env = os.environ if env is None else env
    if env.get("TROPO_ORIGIN") in ("test", "hook"):
        return env["TROPO_ORIGIN"]
    return "loop" if env.get("TROPO_RUN_UID") else "interactive"


def log_root(studio, env=None) -> Path:
    env = os.environ if env is None else env
    override = env.get(ROOT_ENV)
    return Path(override) / "tool-log" if override else Path(studio) / LOG_REL


#: TEST-ONLY machine folder: a test run (TROPO_ORIGIN=test under TROPO_TELEMETRY_ROOT)
#: in a Studio with no clone id must not create anything inside the Studio tree.
REDIRECTED_MACHINE = "redirected"


def _test_redirect(env) -> bool:
    return bool(env.get(ROOT_ENV)) and env.get("TROPO_ORIGIN") == "test"


def machine_id(studio, env=None) -> str:
    """This machine's folder name in `studio`'s log.

    Present and valid: the clone id. Present but INVALID: LookupError, and it is never
    regenerated or repaired here (no line is written). Absent: in a TEST run under a
    redirected root, the literal `redirected`, so the test touches nothing in the
    Studio; in every other run, redirected or not, the canonical load_or_create, so a
    fresh Studio logs its first call and two real Studios never share a folder."""
    env = os.environ if env is None else env
    studio = Path(studio)
    uid = clone_instance.read_clone_instance_uid(studio)
    if uid:
        return uid
    if os.path.lexists(studio / clone_instance.WRITER_INSTANCE_REL):
        raise LookupError("the clone identity is present but invalid")
    if _test_redirect(env):
        return REDIRECTED_MACHINE
    return clone_instance.load_or_create_clone_instance_uid(studio)


def shard_path(studio, env=None) -> Path:
    harness, sess = session_key(env)
    name = f"{harness}-{sess}.jsonl" if sess else f"unbound-{time.strftime('%Y-%m', time.gmtime())}.jsonl"
    return log_root(studio, env) / machine_id(studio, env) / name


def _legal(kind, fields) -> bool:
    """True when `fields` holds exactly `kind`'s keys and every value has its shape.

    SHAPE ONLY, and the one home of it: the writer applies it after its credential
    screen, and the reader applies it alone, so a line that was legal when written
    stays legal whatever the registry says later (Argus A195's ruling, evt 1413)."""
    # Types before any lookup: a reader hands this whatever a line parsed to, and
    # legal JSON of the wrong type ({"k": []}) must read as unreadable, never raise.
    if not isinstance(kind, str) or not isinstance(fields, dict) or kind not in _KEYS:
        return False
    required, optional = _KEYS[kind]
    keys = set(fields)
    if not required <= keys or keys - required - optional or fields.get("k") != kind:
        return False
    return all(key == "k" or _SHAPES[key](value) for key, value in fields.items())


def _screen(kind, fields):
    """`fields` if every key and value is legal for `kind`, else None.

    The WRITER's privacy gate: sess and run fall back to null instead of dropping
    the line, and only here is the credential list consulted."""
    if not isinstance(fields, dict):
        return None
    screened = dict(fields)
    for key in ("sess", "run"):
        if key in screened:
            screened[key] = _safe_id(screened[key], run=(key == "run"))
    return screened if _legal(kind, screened) else None


def _line(kind, fields):
    screened = _screen(kind, fields)
    if screened is None:
        return None
    data = (json.dumps(screened, separators=(",", ":")) + "\n").encode("utf-8")
    return data if len(data) < MAX_LINE else None


def _append(path, line):
    """The only function that writes, with the one broad handler (AC2/T6).

    `path` and `line` are zero-argument callables, called HERE: building the line
    reads the credential prefixes and resolving the shard reads (or creates) the
    clone id, so a failure in either is as inert as a failed write."""
    try:
        data = line()
        if data is None:
            _COUNTERS["screened_out"] += 1
            return False
        target = path()
        target.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(target, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
        _COUNTERS["written"] += 1
        return True
    except LookupError:             # the clone identity is present but invalid
        _COUNTERS["invalid_identity"] += 1
        return False
    except Exception:
        _COUNTERS["failed"] += 1
        return False


def _once(fn):
    memo = []

    def get():
        if not memo:
            memo.append(fn())
        return memo[0]
    return get


def begin(call, tool_file, parent=None, env=None):
    """Append the begin line; return the shard getter the end line must reuse."""
    env = os.environ if env is None else env
    at = _now()
    shard = _once(lambda: shard_path(Path(tool_file).resolve().parents[2], env))

    def line():
        harness, sess = session_key(env)
        fields = {"k": "begin", "v": 1, "i": call, "tool": Path(tool_file).name,
                  "sess": sess, "harness": harness, "origin": origin(env), "at": at}
        if parent is not None:
            fields["parent"] = parent
        if env.get("TROPO_RUN_UID"):
            fields["run"] = env["TROPO_RUN_UID"]
        return _line("begin", fields)
    _append(shard, line)
    return shard


def end(shard, call, out, code, ms, reason=None):
    fields = {"k": "end", "v": 1, "i": call, "out": out, "exit": code, "ms": ms, "at": _now()}
    # A reason outside its shape is left off, never allowed to cost the call its end line.
    if reason is not None and _SHAPES["reason"](reason):
        fields["reason"] = reason
    _append(shard, lambda: _line("end", fields))


def write_session(studio, agent, generation, env=None) -> str:
    """One session line for session_key(env) in `studio`'s log: 'written' or 'skipped: <reason>'."""
    env = os.environ if env is None else env
    harness, sess = session_key(env)
    if not sess:
        return f"skipped: harness {harness} supplied no usable session id"
    fields = {"k": "session", "v": 1, "sess": sess, "harness": harness,
              "agent": agent, "generation": generation, "at": _now()}
    if _append(_once(lambda: shard_path(studio, env)), lambda: _line("session", fields)):
        return "written"
    return "skipped: the line failed the key-and-shape screen or the log is unwritable"


def carry_paths(repo_root, studio=None, env=None) -> tuple:
    """(carried, skipped): this machine's tool-log files to add to a commit of `repo_root`.

    Carried: every file in this machine's folder that is untracked or differs from
    HEAD and lies inside the repository. Skipped: one reason per entry (a file outside
    the repository, named; or why nothing could be carried), never a refusal. Runs
    git; called only by the two sync callers, never on the tool path.

    INERT: any failure carries nothing and returns its reason, so the caller's own
    commit proceeds exactly as it would without a log. The clone id is only read,
    never created or repaired here."""
    try:
        return _carry(repo_root, Path(studio) if studio else _STUDIO,
                      os.environ if env is None else env)
    except Exception as exc:
        return [], [f"{type(exc).__name__}: {exc}"]


def _carry(repo_root, studio: Path, env) -> tuple:
    import subprocess
    if not log_root(studio, env).is_dir():
        return [], []
    uid = clone_instance.read_clone_instance_uid(studio)
    if uid is None and os.path.lexists(studio / clone_instance.WRITER_INSTANCE_REL):
        return [], [f"invalid clone identity at {clone_instance.WRITER_INSTANCE_REL.as_posix()}; "
                    "nothing carried, and it is not repaired"]
    if uid is None:               # no identity yet: this machine has written nothing here,
        uid = REDIRECTED_MACHINE if _test_redirect(env) else None   # except in a test run
    if uid is None:
        return [], []
    folder = log_root(studio, env) / uid
    if not folder.is_dir():
        return [], []
    files = sorted(p for p in folder.glob("*.jsonl") if p.is_file())
    genv = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # A git that cannot answer is named as the reason and carries nothing (Argus
    # A195's ruling, evt 1413): read as "nothing changed" or "outside", it would let
    # a machine stop syncing its log while every commit read clean.
    top = subprocess.run(["git", "-C", str(repo_root), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True, env=genv)
    if top.returncode != 0:
        return [], [f"git rev-parse failed: {top.returncode}"]
    try:
        repo = Path(top.stdout.strip()).resolve()
        rel = folder.resolve().relative_to(repo)
    except ValueError:
        return [], [f"outside this repository: {p}" for p in files]
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain=v1", "-z",
                             "--untracked-files=all", "--", rel.as_posix()],
                            capture_output=True, text=True, env=genv)
    if status.returncode != 0:
        return [], [f"git status failed: {status.returncode}"]
    changed = {entry[3:] for entry in status.stdout.split("\0") if len(entry) > 3}
    carried = [str(repo / rel / p.name) for p in files if (rel / p.name).as_posix() in changed]
    return carried, []


# -- reader --------------------------------------------------------------------


def _dedupe(lines):
    """One copy per (k, i) for begin and end, per (harness, sess, agent, generation) for session."""
    seen, out = set(), []
    for line in lines:
        row = line["row"]
        key = (("session", row["harness"], row["sess"], row["agent"], row["generation"])
               if row["k"] == "session" else (row["k"], row["i"]))
        if key not in seen:
            seen.add(key)
            out.append(line)
    return out


def read_log(root) -> dict:
    """Union of every */*.jsonl under `root`: deduped lines, stats, and the call ids
    whose begin is the last line of its shard.

    A final line without its newline (a write in progress, or a cut) is skipped and
    counted as partial_tail; any other line that is not a legal line is counted as
    unreadable, never silently dropped. Legal means keys and shapes only: the reader
    never consults the credential list, which is the writer's gate."""
    stats = {"shards": 0, "lines": 0, "partial_tail": 0, "unreadable": 0, "duplicates": 0}
    lines, last_ids = [], set()
    for shard in sorted(Path(root).glob("*/*.jsonl")):
        try:
            raw = shard.read_bytes()
        except OSError:
            stats["unreadable"] += 1
            continue
        stats["shards"] += 1
        parts = raw.split(b"\n")
        if parts.pop().strip():
            stats["partial_tail"] += 1
        rows = []
        for part in parts:
            try:
                row = json.loads(part)
            except ValueError:
                row = None
            if not isinstance(row, dict) or not _legal(row.get("k"), row):
                stats["unreadable"] += 1
                continue
            rows.append(row)
        for row in rows:
            lines.append({"machine": shard.parent.name, "shard": shard.name, "row": row})
        if rows and rows[-1]["k"] == "begin":
            last_ids.add(rows[-1]["i"])
    stats["lines"] = len(lines)
    kept = _dedupe(lines)
    stats["duplicates"] = len(lines) - len(kept)
    return {"lines": kept, "last_ids": last_ids, "stats": stats}
