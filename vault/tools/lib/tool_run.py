"""tool_run: the main-guard wrapper that writes a begin and an end line per call.

Dev-spec f0159d2e3913. Each wrapper appends a `begin` line through lib/tool_log.py
before main() runs and an `end` line in a `finally`, so a call that never finishes
still left its begin. No identity is resolved here: the agent is joined at read
time from session lines, so this path imports only tool_log and clone_instance.

WHY A WRAPPER AND NOT A HOOK: there is no shared entry point. The 140 top-level
scripts under vault/tools/ use six guard shapes, measured by AST:

    sys.exit(main())                      85
    raise SystemExit(...)                 33   callee is not always named `main`
    bare main()                           13   discards the return value
    try: sys.exit(main()) except KI        2
    no __main__ guard at all               3   nothing to wrap
    multi-statement guard body             4   hand work, never a codemod

EXIT SEMANTICS ARE PRESERVED, NOT CLEANED UP (Metis ruling, evt_..._00000638).
`run()` replaces `sys.exit(main())` and so exits with main's return. `run_bare()`
replaces a bare `main()` and so DISCARDS it: tropo-generate-update-manifest.py
returns a truthy dict and still exits 0, and AC8/T10 keeps that true. run_bare's
last line is fixed by contract and a control inverts it.

CONTRACT-FIXED SYMBOLS (the v1.101 controls key on them by name):
  * ``run(main, tool_file)`` and ``run_bare(main, tool_file)``;
  * run_bare's final line, ``return None`` under the trailing comment naming T10;
  * exactly one statement assigning the parent-call variable, in _export_parent.
"""
from __future__ import annotations

import os
import sys
import time

from . import tool_log

#: Set for the duration of a run, so a child tool's begin line names this call (AC3/T3).
PARENT_ENV = "TROPO_TOOL_PARENT"

#: Why this call ended, as the tool itself names it (set_reason), or empty. f015c532bd56 item 4.
_REASON: list = []


def set_reason(code) -> None:
    """Name why this call ended, for its end line: a code in tool_log's shape for it
    ([a-z][a-z0-9-]{0,39}); the log writes nothing else. The first user is
    tropo-rebuild-index.py, which names a refused full rebuild with the same code its
    RESULT line prints (f015c532bd56 item 4, argus-a204's ruling)."""
    _REASON[:] = [code]


def _export_parent(call: str) -> None:
    """ONE statement, by contract: the log-parent-env control deletes it."""
    os.environ["TROPO_TOOL_PARENT"] = call


def _outcome(code):
    """(outcome, exit) for a return value or SystemExit code, mirroring CPython:
    None exits 0, an int is itself, anything else prints and exits 1."""
    if code is None:
        return "succeeded", 0
    if isinstance(code, int):
        return ("succeeded" if code == 0 else "failed"), int(code)
    return "failed", 1


#: v1.106 item 13. These only read: where writing is refused they still run, and write no usage line.
READ_ONLY = ("tropo-preflight.py", "tropo-check-identifiers.py", "tropo-check-one.py")
#: Arguments that send a tool to work in a folder other than its own.
FOLDER_FLAGS = ("--root", "--studio", "--studio-root", "--vault-path", "--vault-root")


def _option(words, name):
    for at, word in enumerate(words):
        if word == name and at + 1 < len(words):
            return words[at + 1]
        if word.startswith(name + "="):
            return word[len(name) + 1:]
    return None


def _actor(tool, head):
    """The agent doing this, where the call says. `--agent` is that agent only for these; `tropo-lineage retire --agent`
    may be an executive closing another's record."""
    who = _option(head, "--as")
    if who:
        return who
    if tool in ("tropo-compact-continue.py", "tropo-boot-run.py", "tropo-activate.py") or (
            tool == "tropo-lineage.py" and "born" in head):
        return _option(head, "--agent")
    return None


def _refuse(why):
    print(f"REFUSED: {why} Nothing was written.", file=sys.stderr)
    raise SystemExit(1)


def guard(tool_file) -> bool:
    """v1.106 item 13 (f0155e5606f1), BEFORE anything is written, the usage line included. Exits 1 when a folder this
    run would work in is a crew folder of another Studio, or nobody says which Studio the session came from.
    False: go on. True: go on (it only reads) and write no usage line.

    `--primary <folder>` is taken here, out of sys.argv, so every wrapped tool accepts it."""
    words = sys.argv[1:]
    end = words.index("--") if "--" in words else len(words)
    head, tail = words[:end], words[end:]
    primary = _option(head, "--primary")
    if primary is not None:
        if os.environ.get("TROPO_STUDIO_PRIMARY") not in (None, primary):
            _refuse("--primary and TROPO_STUDIO_PRIMARY name different Studios.")
        at = next(i for i, word in enumerate(head) if word == "--primary" or word.startswith("--primary="))
        del head[at:at + (2 if head[at] == "--primary" else 1)]
        sys.argv[1:] = head + tail
        os.environ["TROPO_STUDIO_PRIMARY"] = primary  # every layer and child of this run gets the same answer
    from . import crew_guard
    tool = os.path.basename(tool_file)
    folders = [os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(tool_file))))]
    folders += [value for value in (_option(head, flag) for flag in FOLDER_FLAGS) if value]
    if tool == "tropo-fleet-ops-night.py":  # it is TOLD its folder, which need not hold this script
        told = os.environ.get("TROPO_NIGHT_STUDIO") or next((w for w in head if not w.startswith("-")), None)
        if told and os.path.isdir(told):
            folders.append(told)
    crew = [folder for folder in folders if crew_guard.under_crew(folder)]
    for folder in crew:
        try:
            home = crew_guard.check(folder, actor=_actor(tool, head))
        except crew_guard.CrewGuardRefusal as why:
            if tool in READ_ONLY:
                return True
            _refuse(why)
        os.environ.setdefault("TROPO_STUDIO_PRIMARY", str(home))
    return False


def _begin(tool_file):
    _REASON.clear()
    call = os.urandom(16).hex()
    shard = tool_log.begin(call, tool_file, os.environ.get(PARENT_ENV))
    _export_parent(call)
    return call, shard, time.perf_counter()


def _end(call, shard, out, code, started):
    tool_log.end(shard, call, out, code, int((time.perf_counter() - started) * 1000),
                 reason=_REASON[0] if _REASON else None)


def run(main, tool_file):
    """Replace `sys.exit(main())` / `raise SystemExit(main())`: exits with main's return."""
    if guard(tool_file):
        sys.exit(main())
    call, shard, started = _begin(tool_file)
    out, code = "failed", None      # an uncaught exception: failed, exit unknown
    try:
        result = main()
        out, code = _outcome(result)
    except SystemExit as exc:
        out, code = _outcome(exc.code)
        raise
    except KeyboardInterrupt:
        out = "interrupted"
        raise
    finally:
        _end(call, shard, out, code, started)
    sys.exit(result)


def run_bare(main, tool_file):
    """Replace a bare `main()` call. The bare guard DISCARDS main's return, so this
    does too: `result` is never turned into an exit code (AC8/T10)."""
    if guard(tool_file):
        main()
        return None
    call, shard, started = _begin(tool_file)
    out, code = "failed", None
    try:
        result = main()
        out, code = "succeeded", 0
    except SystemExit as exc:
        out, code = _outcome(exc.code)
        raise
    except KeyboardInterrupt:
        out = "interrupted"
        raise
    finally:
        _end(call, shard, out, code, started)
    return None  # bare-main: exit semantics preserved (T10)
