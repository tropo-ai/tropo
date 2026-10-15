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
