#!/usr/bin/env python3
"""guard_codemod — wrap every top-level tool's __main__ guard in lib/tool_run (f015cb578f43).

Dev-spec f015cb578f43, slice 2 (AC6, AC10). Lives in lib/ ON PURPOSE: the
population it rewrites is ``vault/tools/*.py``, and a codemod sitting among its
own subjects would make that population 141.

THE POPULATION AND ITS LOCKED NUMBERS. 140 top-level scripts, six guard shapes,
counted by AST independently by Talos T90 and Argus A194 (baseline.json):

    sys.exit(...)             85  ┐
    raise SystemExit(...)     33  │ 133 rewritable, by THIS codemod
    bare call                 13  │ (4 of them wrapped by hand first, as the
    try/except KeyboardInt.    2  ┘  slice-1 representatives)
    multi-statement            4    wrapped by hand, never by a codemod
    no guard                   3    named exceptions: nothing to wrap

A codemod keyed on one dialect silently reaches 64% of tools, so every dialect is
handled explicitly and the counts must reconcile to those numbers EXACTLY, or the
codemod refuses and changes nothing.

CALL-SITE FORMS (fixed by the contract; the controls key on the first):
    plain main                 tool_run.run(main, __file__)
    another callee / args      tool_run.run(lambda: <original expression>, __file__)
    bare call                  tool_run.run_bare(main, __file__)
``run()`` itself ends in ``sys.exit(result)``, so ``sys.exit(main())`` and
``raise SystemExit(main())`` both become the bare statement ``tool_run.run(...)``
exactly as the four hand-wrapped representatives already read.

THE IMPORT GOES INSIDE THE GUARD, NOT AT MODULE LEVEL. Other tools and tests load
these scripts as MODULES (importlib, e.g. tropo-rebuild-index loads
tropo-preflight.py), sometimes from a context where vault/tools is not on
sys.path. A module-level ``from lib import tool_run`` would add a new way for
that import to fail; inside the guard it runs only when the file is the program,
where sys.path[0] is vault/tools. No line above the guard moves, so no traceback
line number inside a tool changes either.

AND THE GUARD DEGRADES (f0159d2e3913, Argus A195 ruling 6). A tool copied alone, with
no Studio lib/ beside it, must still run exactly as it did before the wrap, so the
import sits in `try: ... except ImportError: tool_run = None` and the guard calls the
wrapper only when it imported, else runs the ORIGINAL statement, verbatim, in the else
branch. The classifier reports `degrades` and verifies that the fallback runs the same
expression the same way; the plain two-line form still classifies as wrapped, so the
census at 383067854 (four plain hand representatives) still reconciles.

SELF-VERIFYING. Per file: exactly one guard, exactly one dialect match, the new
text compiles, re-parses as wrapped in the expected form, every module statement
other than the guard is AST-identical, and the wrapped expression is
AST-identical to the one it replaced. Globally: the before counts reconcile to
the locked numbers, the after census shows every rewritable script wrapped, and
the set of files whose bytes changed equals the set planned. Every change is
printed. ``--check`` does all of it and writes nothing.

    python3 vault/tools/lib/guard_codemod.py --check     # plan + reconcile, read-only
    python3 vault/tools/lib/guard_codemod.py --apply     # rewrite + manifest + re-verify

The live classifier (``classify_source``/``live_census``) is also what
``tropo-drain-tool-telemetry.py coverage`` reads, so coverage and the codemod
cannot disagree about what "wrapped" means.

THE RECORD IS FROZEN HISTORY; THE LIVE RULE IS COVERAGE (f015b667013a, Argus A196
ruling on T93's event 673). The manifest and baseline record what the v1.101 codemod
did to 140 scripts, and the locked numbers pin THAT record. Once the record exists, a
script it does not list was born after the migration: wrapped, it reads as
``born-wrapped`` and is reported, never refused and never added to the record; not
wrapped, it is refused, because the live rule is 0 unwrapped. The exact
reconciliation to 140 applies to the record's rows, never to the live directory, so
a new tool needs no registration step. The record lives beside this lib, in
``guard_codemod_record/``, because the box ships this lib and its tests: until
2026-09-26 it lived under ``boards/``, which does not ship, and ``--check`` refused
in every extracted box.
"""
from __future__ import annotations

import argparse
import ast
import difflib
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path(__file__).resolve().parents[3]          # lib -> tools -> vault -> studio
POPULATION_GLOB = "vault/tools/*.py"
#: The v1.101 migration record. It ships with this lib; nothing shipped may read an
#: unshipped file (studio memory 1734b067). Moved from boards/argus/v1101/telemetry/.
RECORD_DIR_REL = Path("vault/tools/lib/guard_codemod_record")
MANIFEST_REL = RECORD_DIR_REL / "guard-manifest.json"
BASELINE_REL = RECORD_DIR_REL / "baseline.json"
SPEC_UID = "f015cb578f43"

SYS_EXIT = "sys.exit(...)"
RAISE = "raise SystemExit(...)"
BARE = "bare call"
KI = "try-keyboardinterrupt"
MULTI = "multi-statement"
NOGUARD = "no-guard"
#: A census status, never a dialect: wrapped, and absent from a record that exists.
BORN_WRAPPED = "born-wrapped"

REWRITABLE = (SYS_EXIT, RAISE, BARE, KI)
DIALECTS = REWRITABLE + (MULTI, NOGUARD)

#: The locked census (spec f015cb578f43 §Current State; baseline.json at 341203943).
LOCKED = {SYS_EXIT: 85, RAISE: 33, BARE: 13, KI: 2, MULTI: 4, NOGUARD: 3}
LOCKED_TOTAL = 140
LOCKED_REWRITABLE = 133

#: The three guardless modules. Named, so an unnamed guardless script is a refusal.
NAMED_EXCEPTIONS = {
    "loop_metering_gateway.py": "library module, no __main__ guard",
    "test_enum_check.py": "module-level script, no __main__ guard",
    "tropo-distiller-model-edge.py": "library module, no __main__ guard",
    # Argus A195 ruling (T91 evt 602): this script HAS a guard but is never wrapped.
    # Its original dialect still counts in the census; it is neither wrapped nor pending.
    "tropo-navblock-strip.py": ("git process filter: invoked by git, not a tool call; must not "
                                "import Studio libraries or write during checkout"),
}
#: The named exceptions that have a __main__ guard and are deliberately left unwrapped.
GUARDED_EXCEPTIONS = {"tropo-navblock-strip.py"}

#: Slice-1 representatives, wrapped by hand before this codemod existed. Their
#: ORIGINAL dialect cannot be read back from the wrapped form (run() replaces both
#: sys.exit and raise SystemExit), so it is declared here and cross-checked against
#: baseline.json. The codemod never touches these files.
HAND_WRAPPED_REPRESENTATIVES = {
    "tropo-boot-run.py": RAISE,
    "tropo-check-publish-state.py": SYS_EXIT,
    "tropo-generate-update-manifest.py": BARE,
    "tropo-smoke.py": KI,
}

#: Multi-statement guards: hand work, never the codemod.
HAND_MULTI_STATEMENT = {
    "tropo-build-release.py",
    "tropo-office-styles.py",
    "tropo-rebuild-index.py",
    "tropo-validate-capability-membership.py",
}

#: The kind of wrapped guard each original dialect must end up as.
EXPECTED_WRAPPED_KIND = {SYS_EXIT: "run", RAISE: "run", BARE: "run_bare", KI: "run-ki", MULTI: "hand"}
#: A multi-statement guard may also end as one call on an entry function that holds the
#: whole old body, which is how tropo-build-release.py and tropo-rebuild-index.py keep
#: every path inside the record. Census only: the codemod never rewrites these.
MULTI_WRAPPED_KINDS = ("hand", "run", "run_bare")

IMPORT_LINE = "from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)"


class Refused(Exception):
    """The codemod will not proceed. Nothing has been written."""


# ---------------------------------------------------------------------------
# Live classification (shared with the drainer's `coverage`)
# ---------------------------------------------------------------------------

def _is_main_test(node) -> bool:
    if not isinstance(node, ast.Compare) or len(node.ops) != 1 or not isinstance(node.ops[0], ast.Eq):
        return False
    sides = [node.left, node.comparators[0]]
    names = [s for s in sides if isinstance(s, ast.Name) and s.id == "__name__"]
    consts = [s for s in sides if isinstance(s, ast.Constant) and s.value == "__main__"]
    return len(names) == 1 and len(consts) == 1


def _guards(tree) -> list:
    return [n for n in tree.body if isinstance(n, ast.If) and _is_main_test(n.test)]


def _is_tool_run_import(node) -> bool:
    """`from lib import tool_run`, or `tool_run = __import__("lib.tool_run", ...)`, the
    by-name form a stdlib-only tool (tropo-smoke.py, its AC3) uses for the same import."""
    if isinstance(node, ast.ImportFrom):
        return (node.module == "lib" and node.level == 0
                and any(a.name == "tool_run" and a.asname is None for a in node.names))
    return (isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "tool_run"
            and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "__import__" and node.value.args
            and isinstance(node.value.args[0], ast.Constant) and node.value.args[0].value == "lib.tool_run")


# ---------------------------------------------------------------------------
# The degrade form (f0159d2e3913, Argus A195 ruling 6): a wrapped guard must still run
# when the tool is copied somewhere with no Studio lib/ beside it, exactly as its
# pre-wrap dialect did:
#
#     try:
#         from lib import tool_run  # ...
#     except ImportError:
#         tool_run = None
#     if tool_run:
#         tool_run.run(main, __file__)
#     else:
#         sys.exit(main())           # the original statement, verbatim
# ---------------------------------------------------------------------------

DEGRADE_HANDLER = "except ImportError:  # no Studio lib/ beside this copy: run as before the wrap"


def _is_degrade_try(node) -> bool:
    if not (isinstance(node, ast.Try) and len(node.body) == 1 and _is_tool_run_import(node.body[0])
            and len(node.handlers) == 1 and not node.orelse and not node.finalbody):
        return False
    handler = node.handlers[0]
    return (isinstance(handler.type, ast.Name) and handler.type.id == "ImportError"
            and handler.name is None and len(handler.body) == 1
            and isinstance(handler.body[0], ast.Assign) and len(handler.body[0].targets) == 1
            and isinstance(handler.body[0].targets[0], ast.Name)
            and handler.body[0].targets[0].id == "tool_run"
            and isinstance(handler.body[0].value, ast.Constant) and handler.body[0].value.value is None)


def _is_degrade_if(node, call) -> bool:
    return (isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "tool_run"
            and len(node.body) == 1 and isinstance(node.body[0], ast.Expr) and node.body[0].value is call
            and len(node.orelse) == 1)


def _called(call):
    """The expression the wrapper runs: `f` -> f(), `lambda: X` -> X."""
    arg = call.args[0]
    return arg.body if isinstance(arg, ast.Lambda) else ast.Call(func=arg, args=[], keywords=[])


def _fallback_ok(call, stmt) -> bool:
    """The else branch runs the same expression the way the pre-wrap guard did: run()
    as sys.exit(E) or raise SystemExit(E); run_bare() as the bare expression E."""
    want = ast.dump(_called(call))
    if call.func.attr == "run_bare":
        return isinstance(stmt, ast.Expr) and ast.dump(stmt.value) == want
    if isinstance(stmt, ast.Expr) and _is_sys_exit_call(stmt.value) and _one_arg(stmt.value):
        return ast.dump(stmt.value.args[0]) == want
    return (isinstance(stmt, ast.Raise) and stmt.cause is None and isinstance(stmt.exc, ast.Call)
            and isinstance(stmt.exc.func, ast.Name) and stmt.exc.func.id == "SystemExit"
            and _one_arg(stmt.exc) and ast.dump(stmt.exc.args[0]) == want)


def _collapse(stmts, call) -> tuple:
    """(stmts with a degrade pair replaced by the bare call statement, degrades, problem)."""
    for n in range(len(stmts) - 1):
        if _is_degrade_try(stmts[n]) and _is_degrade_if(stmts[n + 1], call):
            if not _fallback_ok(call, stmts[n + 1].orelse[0]):
                return stmts, False, (f"line {stmts[n + 1].orelse[0].lineno}: the fallback does not "
                                      "run the wrapped expression as the pre-wrap guard did")
            expr = ast.copy_location(ast.Expr(value=call), stmts[n + 1])
            return stmts[:n] + [expr] + stmts[n + 2:], True, None
    return stmts, False, None


def _wrapper_calls(guard) -> list:
    return [n for n in ast.walk(guard)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "tool_run"
            and n.func.attr in ("run", "run_bare")]


def _is_sys_exit_call(node) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "sys"
            and node.func.attr == "exit")


def _one_arg(call) -> bool:
    return len(call.args) == 1 and not call.keywords and not isinstance(call.args[0], ast.Starred)


def _ki_try(stmt, inner_ok) -> bool:
    """try: <one inner stmt> except KeyboardInterrupt: sys.exit(130), nothing else."""
    if not isinstance(stmt, ast.Try) or stmt.orelse or stmt.finalbody or len(stmt.handlers) != 1:
        return False
    handler = stmt.handlers[0]
    if not (isinstance(handler.type, ast.Name) and handler.type.id == "KeyboardInterrupt"):
        return False
    body = [s for s in stmt.body if not _is_tool_run_import(s)]
    return len(body) == 1 and inner_ok(body[0])


def dialect_of_statements(body) -> tuple:
    """(dialect, target statement or None) for an UNWRAPPED guard body."""
    if len(body) == 1:
        stmt = body[0]
        if isinstance(stmt, ast.Expr) and _is_sys_exit_call(stmt.value) and _one_arg(stmt.value):
            return SYS_EXIT, stmt
        if (isinstance(stmt, ast.Raise) and stmt.cause is None and isinstance(stmt.exc, ast.Call)
                and isinstance(stmt.exc.func, ast.Name) and stmt.exc.func.id == "SystemExit"
                and _one_arg(stmt.exc)):
            return RAISE, stmt
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and not _is_sys_exit_call(stmt.value):
            return BARE, stmt
        if _ki_try(stmt, lambda s: isinstance(s, ast.Expr) and _is_sys_exit_call(s.value) and _one_arg(s.value)):
            return KI, stmt.body[0]
    return MULTI, None


#: Nodes that run code, or end the process, when the statement holding them executes.
_EXECUTES = (ast.Call, ast.Raise, ast.Assert, ast.Await, ast.Yield, ast.YieldFrom)


def _executes_code(node) -> bool:
    """True when executing this statement can run code or exit. A def runs only its
    decorators and defaults when defined, never its body, so the body is not searched."""
    stack = [node]
    while stack:
        n = stack.pop()
        if isinstance(n, _EXECUTES):
            return True
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            stack.extend(getattr(n, "decorator_list", []))
            stack.extend(n.args.defaults)
            stack.extend(d for d in n.args.kw_defaults if d is not None)
            continue
        stack.extend(ast.iter_child_nodes(n))
    return False


def _code_outside_the_record(body, call):
    """Why a hand-wrapped guard is NOT wrapped, or None when it is.

    A hand guard counts as wrapped only when every path through it passes the one
    tool_run call: the call is its own top-level statement, and every other statement
    only imports, defines, or assigns without calling anything. The case this exists
    for (Metis G146 on 4259336f4): tropo-build-release.py dispatched its stamp-only
    gestures and raised SystemExit BEFORE the call, so a successful stamp recorded
    nothing while this classifier, and so coverage, said the tool was wrapped.
    """
    holder = [s for s in body if any(n is call for n in ast.walk(s))]
    if len(holder) != 1 or not (isinstance(holder[0], ast.Expr) and holder[0].value is call):
        return (f"line {call.lineno}: the tool_run call is not its own top-level statement "
                f"of the guard, so a path can skip the record")
    for stmt in body:
        if stmt is not holder[0] and _executes_code(stmt):
            return (f"line {stmt.lineno}: the guard runs code outside the tool_run call, "
                    f"so a path through it can end without a record")
    return None


def classify_source(text: str) -> dict:
    """Live facts about one script. Never raises on a parse error: it reports it."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        return {"status": "unparseable", "detail": f"SyntaxError: {exc}"}
    guards = _guards(tree)
    if not guards:
        return {"status": "no-guard", "live_dialect": NOGUARD}
    if len(guards) > 1:
        return {"status": "anomaly", "detail": f"{len(guards)} __main__ guards"}
    guard = guards[0]
    calls = _wrapper_calls(guard)
    if not calls:
        dialect, _ = dialect_of_statements(guard.body)
        return {"status": "unwrapped", "live_dialect": dialect, "guard_line": guard.lineno}
    if len(calls) > 1:
        return {"status": "anomaly", "detail": f"{len(calls)} tool_run calls in one guard"}
    call = calls[0]
    imported = any(_is_tool_run_import(n) for n in tree.body) or any(
        _is_tool_run_import(n) for n in ast.walk(guard))
    if not imported:
        return {"status": "unwrapped", "live_dialect": MULTI, "guard_line": guard.lineno,
                "detail": "tool_run is called but never imported"}
    if not (len(call.args) == 2 and not call.keywords and isinstance(call.args[1], ast.Name)
            and call.args[1].id == "__file__"):
        return {"status": "unwrapped", "live_dialect": MULTI, "guard_line": guard.lineno,
                "detail": "tool_run call is not (callable, __file__)"}
    # The degrade form collapses to the bare call statement, at the top of the guard or
    # inside the KeyboardInterrupt dialect's try, before the shape checks below.
    body, degrades, problem = _collapse(list(guard.body), call)
    if not degrades and not problem and len(body) == 1 and isinstance(body[0], ast.Try):
        inner, degrades, problem = _collapse(list(body[0].body), call)
        if degrades:
            outer = body[0]
            body = [ast.copy_location(ast.Try(body=inner, handlers=outer.handlers,
                                              orelse=outer.orelse, finalbody=outer.finalbody), outer)]
    if problem:
        return {"status": "unwrapped", "live_dialect": MULTI, "guard_line": guard.lineno,
                "detail": problem}
    body = [s for s in body if not _is_tool_run_import(s)]
    is_call_stmt = (lambda s: isinstance(s, ast.Expr) and s.value is call)
    if len(body) == 1 and is_call_stmt(body[0]):
        kind = call.func.attr                         # "run" | "run_bare"
    elif len(body) == 1 and call.func.attr == "run" and _ki_try(body[0], is_call_stmt):
        kind = "run-ki"
    else:
        kind = "hand"
        outside = _code_outside_the_record(body, call)
        if outside:
            return {"status": "unwrapped", "live_dialect": MULTI, "guard_line": guard.lineno,
                    "detail": outside}
    return {"status": "wrapped", "wrapped_kind": kind, "entry": call.func.attr,
            "guard_line": guard.lineno, "degrades": degrades}


def population(root: Path) -> list:
    return sorted(p for p in Path(root).glob(POPULATION_GLOB) if p.is_file())


def live_census(root: Path) -> list:
    """One row per top-level script: {path, name, status, ...}. Read-only."""
    out = []
    for path in population(root):
        row = classify_source(path.read_text(encoding="utf-8", errors="replace"))
        row["path"] = path.relative_to(root).as_posix()
        row["name"] = path.name
        if row["status"] == "no-guard":
            row["status"] = "named-exception" if path.name in NAMED_EXCEPTIONS else "unwrapped"
        elif path.name in GUARDED_EXCEPTIONS:
            if row["status"] == "wrapped":
                row = {"status": "unwrapped", "live_dialect": MULTI,
                       "detail": "a named exception must never be wrapped: " + NAMED_EXCEPTIONS[path.name],
                       "path": row["path"], "name": path.name}
            elif row["status"] == "unwrapped":
                row["status"] = "named-exception"
        out.append(row)
    return out


# ---------------------------------------------------------------------------
# Rewrite
# ---------------------------------------------------------------------------

def _src(text, node) -> str:
    seg = ast.get_source_segment(text, node)
    if seg is None:
        raise Refused("could not recover source for a node")
    return seg


def _wrapped_expr(dialect, stmt):
    """(entry, the original expression node) for a target statement."""
    if dialect in (SYS_EXIT, KI):
        return "run", stmt.value.args[0]
    if dialect == RAISE:
        return "run", stmt.exc.args[0]
    if dialect == BARE:
        return "run_bare", stmt.value
    raise Refused(f"not a rewritable dialect: {dialect}")


def _is_plain_main(expr) -> bool:
    return (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "main"
            and not expr.args and not expr.keywords)


def plan_rewrite(rel: str, text: str) -> dict:
    """The exact new text for one unwrapped rewritable script, verified. Raises Refused."""
    tree = ast.parse(text)
    guards = _guards(tree)
    if len(guards) != 1:
        raise Refused(f"{rel}: expected exactly one __main__ guard, found {len(guards)}")
    guard = guards[0]
    if _wrapper_calls(guard):
        raise Refused(f"{rel}: already wrapped")
    dialect, stmt = dialect_of_statements(guard.body)
    if dialect not in REWRITABLE:
        raise Refused(f"{rel}: {dialect} is not rewritable by the codemod")
    # Candidate rewrite sites: every expression/raise statement in the guard outside
    # an except handler (the KI guard's own `sys.exit(130)` is kept, never rewritten).
    handler_nodes = {id(n) for h in ast.walk(guard) if isinstance(h, ast.ExceptHandler)
                     for n in ast.walk(h)}
    matches = sum(1 for s in ast.walk(guard)
                  if isinstance(s, (ast.Expr, ast.Raise)) and id(s) not in handler_nodes)
    if matches != 1:
        raise Refused(f"{rel}: {matches} matches for {dialect} in the guard (need exactly one)")

    lines = text.splitlines(keepends=True)
    first, last = stmt.lineno, stmt.end_lineno
    lead = lines[first - 1][:stmt.col_offset]
    trail = lines[last - 1][stmt.end_col_offset:]
    if lead.strip() or trail.strip():
        raise Refused(f"{rel}: the guard statement shares a line with other code")
    newline = "\r\n" if lines[last - 1].endswith("\r\n") else "\n"
    indent = lead

    entry, expr = _wrapped_expr(dialect, stmt)
    if entry == "run_bare" and not _is_plain_main(expr):
        callee = f"lambda: {_src(text, expr)}"
    elif entry == "run" and _is_plain_main(expr):
        callee = "main"
    elif entry == "run_bare":
        callee = "main"
    else:
        callee = f"lambda: {_src(text, expr)}"
    call_line = f"tool_run.{entry}({callee}, __file__)"
    # The degrade form: the original statement, verbatim, one level deeper, is the
    # else branch, so a copy of the tool with no lib/ beside it runs exactly as before.
    original = [f"    {line}" if line.strip() else line for line in lines[first - 1:last]]
    replacement = [f"{indent}try:{newline}",
                   f"{indent}    {IMPORT_LINE}{newline}",
                   f"{indent}{DEGRADE_HANDLER}{newline}",
                   f"{indent}    tool_run = None{newline}",
                   f"{indent}if tool_run:{newline}",
                   f"{indent}    {call_line}{newline}",
                   f"{indent}else:{newline}"] + original
    new_lines = lines[:first - 1] + replacement + lines[last:]
    new_text = "".join(new_lines)

    # --- verification: every claim below is checked, none assumed -------------
    try:
        compile(new_text, rel, "exec")
    except SyntaxError as exc:
        raise Refused(f"{rel}: rewrite does not compile: {exc}")
    new_tree = ast.parse(new_text)
    live = classify_source(new_text)
    if live.get("status") != "wrapped" or live.get("wrapped_kind") != EXPECTED_WRAPPED_KIND[dialect]:
        raise Refused(f"{rel}: rewrite re-parses as {live}, expected {EXPECTED_WRAPPED_KIND[dialect]}")
    if not live.get("degrades"):
        raise Refused(f"{rel}: rewrite does not degrade when lib/ is absent")
    fallback = [n for n in ast.walk(_guards(ast.parse(new_text))[0])
                if isinstance(n, ast.If) and isinstance(n.test, ast.Name) and n.test.id == "tool_run"]
    if len(fallback) != 1 or ast.dump(fallback[0].orelse[0]) != ast.dump(stmt):
        raise Refused(f"{rel}: the fallback is not the original statement")
    old_rest = [ast.dump(n) for n in tree.body if n is not guard]
    new_guards = _guards(new_tree)
    new_rest = [ast.dump(n) for n in new_tree.body if n is not new_guards[0]]
    if old_rest != new_rest:
        raise Refused(f"{rel}: a module statement outside the guard changed")
    call = _wrapper_calls(new_guards[0])[0]
    arg = call.args[0]
    got = arg.body if isinstance(arg, ast.Lambda) else ast.Call(func=arg, args=[], keywords=[])
    if ast.dump(got) != ast.dump(expr):
        raise Refused(f"{rel}: the wrapped expression is not the original expression")
    hunks = [op for op in difflib.SequenceMatcher(a=lines, b=new_lines, autojunk=False).get_opcodes()
             if op[0] != "equal"]
    if len(hunks) != 1:
        raise Refused(f"{rel}: expected one contiguous change, found {len(hunks)}")
    return {"path": rel, "dialect": dialect, "old": [l.rstrip("\r\n") for l in lines[first - 1:last]],
            "new": [l.rstrip("\r\n") for l in replacement], "text": new_text,
            "call_form": call_line, "line": first}


# ---------------------------------------------------------------------------
# Census with original dialects, reconciliation, manifest
# ---------------------------------------------------------------------------

def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _baseline_members(root: Path):
    data = _load_json(root / BASELINE_REL)
    if not isinstance(data, dict) or not isinstance(data.get("guard_dialect_members"), dict):
        return None
    out = {}
    raw = data["guard_dialect_members"]
    # baseline.json lists only the non-dominant dialects; the rest are sys.exit or raise.
    for dialect, members in raw.items():
        for rel in members:
            out[Path(rel).name] = dialect
    return out


def census(root: Path, manifest_path: Path) -> dict:
    """Live census plus each script's ORIGINAL dialect, reconciled. Raises Refused.

    ``rows`` are the record's population: every script when no record exists yet (the
    migration itself), else only the scripts the record lists. ``born`` are live
    scripts a present record does not list, all wrapped; an unwrapped one is refused.
    """
    prior = _load_json(manifest_path) if manifest_path.is_file() else None
    prior_rows = {}
    recorded = isinstance(prior, dict) and isinstance(prior.get("scripts"), list)
    if recorded:
        for row in prior["scripts"]:
            if isinstance(row, dict):
                prior_rows[row.get("path")] = row
    baseline = _baseline_members(root)
    rows, born = [], []
    for live in live_census(root):
        rel, name, status = live["path"], live["name"], live["status"]
        if status in ("unparseable", "anomaly"):
            raise Refused(f"{rel}: {status}: {live.get('detail')}")
        if recorded and rel not in prior_rows and name not in NAMED_EXCEPTIONS:
            # Born after the migration record: the live rule is coverage, not a count.
            if status != "wrapped":
                reason = live.get("detail") or (
                    "no __main__ guard" if live.get("live_dialect") == NOGUARD
                    else f"guard is {live.get('live_dialect')} with no tool_run call")
                raise Refused(f"{rel}: not in the v1.101 record and not wrapped ({reason}); "
                              f"a tool born after the migration must be born wrapped")
            born.append({"path": rel, "name": name, "status": BORN_WRAPPED,
                         "wrapped_kind": live["wrapped_kind"], "degrades": live.get("degrades")})
            continue
        if status == "named-exception":
            # A guarded exception keeps its original dialect in the locked census.
            dialect = live["live_dialect"] if name in GUARDED_EXCEPTIONS else NOGUARD
        elif live.get("live_dialect") == NOGUARD:
            raise Refused(f"{rel}: no __main__ guard and not a named exception")
        elif status == "unwrapped":
            dialect = live["live_dialect"]
            if name in HAND_WRAPPED_REPRESENTATIVES:
                raise Refused(f"{rel}: a hand-wrapped representative is no longer wrapped")
        else:                                              # wrapped
            if name in HAND_WRAPPED_REPRESENTATIVES:
                dialect = HAND_WRAPPED_REPRESENTATIVES[name]
            elif name in HAND_MULTI_STATEMENT:
                dialect = MULTI
            elif rel in prior_rows and prior_rows[rel].get("original_dialect") in REWRITABLE:
                dialect = prior_rows[rel]["original_dialect"]
            else:
                raise Refused(f"{rel}: wrapped, but its original dialect is recorded nowhere")
            allowed = MULTI_WRAPPED_KINDS if dialect == MULTI else (EXPECTED_WRAPPED_KIND[dialect],)
            if live["wrapped_kind"] not in allowed:
                raise Refused(f"{rel}: wrapped as {live['wrapped_kind']}, which a {dialect} guard "
                              f"never becomes (expected {' or '.join(allowed)})")
        if name in HAND_MULTI_STATEMENT and dialect != MULTI:
            raise Refused(f"{rel}: declared multi-statement but classifies as {dialect}")
        if dialect == MULTI and name not in HAND_MULTI_STATEMENT:
            raise Refused(f"{rel}: multi-statement guard not in the declared hand list")
        if baseline is not None and name in baseline and baseline[name] != dialect:
            raise Refused(f"{rel}: classified {dialect}, baseline.json says {baseline[name]}")
        if baseline is not None and name not in baseline and dialect not in (SYS_EXIT, RAISE):
            raise Refused(f"{rel}: classified {dialect}, absent from baseline.json's member lists")
        if name in HAND_WRAPPED_REPRESENTATIVES:
            wrapped_by = "hand (slice-1 representative)"
        elif dialect == MULTI:
            wrapped_by = "hand (multi-statement)"
        elif dialect == NOGUARD or status == "named-exception":
            wrapped_by = None
        else:
            wrapped_by = "codemod"
        rows.append({"path": rel, "name": name, "original_dialect": dialect, "status": status,
                     "wrapped_kind": live.get("wrapped_kind"), "wrapped_by": wrapped_by})
    for name in NAMED_EXCEPTIONS:
        if not any(r["name"] == name and r["status"] == "named-exception" for r in rows):
            raise Refused(f"named exception {name} is missing or has a guard")
    return {"rows": rows, "born": born, "baseline_checked": baseline is not None,
            "prior_manifest": manifest_path if prior is not None else None}


def reconcile(rows) -> dict:
    """Counts per dialect; Refused unless they equal the locked census exactly."""
    table = {}
    for d in DIALECTS:
        members = [r for r in rows if r["original_dialect"] == d]
        table[d] = {"census": len(members), "locked": LOCKED[d],
                    "wrapped": sum(r["status"] == "wrapped" for r in members),
                    "pending": sum(r["status"] == "unwrapped" for r in members)}
    problems = [f"{d}: census {t['census']} != locked {t['locked']}" for d, t in table.items()
                if t["census"] != t["locked"]]
    if len(rows) != LOCKED_TOTAL:
        problems.append(f"population {len(rows)} != locked {LOCKED_TOTAL}")
    if problems:
        raise Refused("counts do not reconcile to the locked census: " + "; ".join(problems))
    return table


def build_manifest(rows) -> dict:
    wrapped = [r for r in rows if r["status"] == "wrapped"]
    return {
        "schema": "tropo-guard-manifest/1",
        "spec": SPEC_UID,
        "generated_by": "vault/tools/lib/guard_codemod.py --apply",
        "population": POPULATION_GLOB,
        "population_size": len(rows),
        "counts": {
            "wrapped": len(wrapped),
            "named_exceptions": sum(r["status"] == "named-exception" for r in rows),
            "unwrapped": sum(r["status"] == "unwrapped" for r in rows),
            "by_original_dialect": {d: sum(r["original_dialect"] == d for r in rows) for d in DIALECTS},
            "wrapped_by": {w: sum(r["wrapped_by"] == w for r in wrapped)
                           for w in ("codemod", "hand (slice-1 representative)", "hand (multi-statement)")},
        },
        "named_exceptions": {n: NAMED_EXCEPTIONS[n] for n in sorted(NAMED_EXCEPTIONS)},
        "scripts": [{"path": r["path"], "original_dialect": r["original_dialect"],
                     "status": r["status"], "wrapped_kind": r["wrapped_kind"],
                     "wrapped_by": r["wrapped_by"]} for r in rows],
    }


def _manifest_text(manifest) -> str:
    return json.dumps(manifest, indent=1, sort_keys=False) + "\n"


def _print_table(table, out):
    print(f"  {'dialect':26s} {'census':>6} {'locked':>6} {'wrapped':>7} {'pending':>7}", file=out)
    for d in REWRITABLE:
        t = table[d]
        print(f"  {d:26s} {t['census']:>6} {t['locked']:>6} {t['wrapped']:>7} {t['pending']:>7}", file=out)
    rw = {k: sum(table[d][k] for d in REWRITABLE) for k in ("census", "locked", "wrapped", "pending")}
    print(f"  {'= rewritable':26s} {rw['census']:>6} {rw['locked']:>6} {rw['wrapped']:>7} {rw['pending']:>7}", file=out)
    t = table[MULTI]
    print(f"  {'multi-statement (hand)':26s} {t['census']:>6} {t['locked']:>6} {t['wrapped']:>7} {t['pending']:>7}", file=out)
    t = table[NOGUARD]
    print(f"  {'no-guard (named exc.)':26s} {t['census']:>6} {t['locked']:>6} {'-':>7} {'-':>7}", file=out)
    total = sum(table[d]["census"] for d in DIALECTS)
    print(f"  {'= accounted':26s} {total:>6} {LOCKED_TOTAL:>6}", file=out)
    return rw




def _print_changes(plans, verb, out):
    print(f"CHANGES ({len(plans)} {verb})", file=out)
    for p in plans:
        print(f"  {p['path']}:{p['line']}  [{p['dialect']}]", file=out)
        for line in p["old"]:
            print(f"    - {line.strip()}", file=out)
        for line in p["new"]:
            print(f"    + {line.strip()}", file=out)


def _print_born(born, out):
    """Tools born after the record: reported, never refused, never recorded."""
    print(f"born after the v1.101 record: {len(born)} (wrapped at birth; not in the record, "
          f"which stays frozen)", file=out)
    for r in born:
        print(f"  BORN    {r['path']}  [{r['wrapped_kind']}]", file=out)


def _plan_all(root: Path, rows) -> tuple:
    """(plans, refusals) for every unwrapped rewritable script. Writes nothing."""
    plans, refused = [], []
    for r in rows:
        if r["status"] != "unwrapped" or r["original_dialect"] not in REWRITABLE:
            continue
        try:
            plan = plan_rewrite(r["path"], (root / r["path"]).read_text(encoding="utf-8"))
        except Refused as exc:
            refused.append(str(exc))
            continue
        if plan["dialect"] != r["original_dialect"]:
            refused.append(f"{r['path']}: plan dialect {plan['dialect']} != census {r['original_dialect']}")
            continue
        plans.append(plan)
    return plans, refused


def _counts_line(table) -> str:
    rw = {k: sum(table[d][k] for d in REWRITABLE) for k in ("census", "wrapped", "pending")}
    return (f"{table[SYS_EXIT]['census']} + {table[RAISE]['census']} + {table[BARE]['census']}"
            f" + {table[KI]['census']} = {rw['census']} rewritable "
            f"({rw['wrapped']} wrapped + {rw['pending']} pending for the codemod), "
            f"{table[MULTI]['census']} multi-statement for hand ({table[MULTI]['wrapped']} wrapped), "
            f"{table[NOGUARD]['census']} named exceptions = "
            f"{sum(table[d]['census'] for d in DIALECTS)} accounted; "
            f"{len(GUARDED_EXCEPTIONS)} guarded named exception never wrapped "
            f"({', '.join(sorted(GUARDED_EXCEPTIONS))})")


def _rel(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def check(root: Path, manifest_path: Path, out=sys.stdout) -> int:
    """--check: census, reconcile, plan every rewrite with its verification. Read-only."""
    print(f"guard_codemod --check  root={root}", file=out)
    state = census(root, manifest_path)
    rows = state["rows"]
    table = reconcile(rows)
    print(f"population: {len(rows)} top-level scripts ({POPULATION_GLOB}); "
          f"baseline.json cross-check: {'yes' if state['baseline_checked'] else 'ABSENT'}", file=out)
    rw = _print_table(table, out)
    plans, refused = _plan_all(root, rows)
    _print_changes(plans, "would rewrite", out)
    for msg in refused:
        print(f"  REFUSED {msg}", file=out)
    for r in rows:
        if r["status"] == "unwrapped" and r["original_dialect"] == MULTI:
            print(f"  HAND    {r['path']}  [multi-statement: wrapped by hand, never by the codemod]", file=out)
    _print_born(state["born"], out)
    print(f"files with other than exactly one rewrite: {len(refused)}", file=out)
    manifest_state = "absent (written by --apply)"
    if manifest_path.is_file():
        current = _manifest_text(build_manifest(rows))
        manifest_state = ("current" if manifest_path.read_text(encoding="utf-8") == current
                          else "STALE (differs from the live census)")
    print(f"manifest {_rel(root, manifest_path)}: {manifest_state}", file=out)
    if refused or len(plans) != rw["pending"]:
        print(f"REFUSED: {len(plans)} verified plans for {rw['pending']} pending rewritable scripts",
              file=out)
        return 1
    print(f"RECONCILED: {_counts_line(table)}", file=out)
    return 1 if manifest_state.startswith("STALE") else 0


def apply_and_verify(root: Path, manifest_path: Path, out=sys.stdout) -> int:
    """--apply: plan (every check), write, re-census from disk, write manifest, re-verify."""
    print(f"guard_codemod --apply  root={root}", file=out)
    state = census(root, manifest_path)
    rows = state["rows"]
    before = reconcile(rows)
    print(f"population: {len(rows)} top-level scripts ({POPULATION_GLOB}); "
          f"baseline.json cross-check: {'yes' if state['baseline_checked'] else 'ABSENT'}", file=out)
    print("BEFORE", file=out)
    rw_before = _print_table(before, out)
    plans, refused = _plan_all(root, rows)
    if refused:
        raise Refused("; ".join(refused))
    hand_pending = [r["path"] for r in rows if r["status"] == "unwrapped" and r["original_dialect"] == MULTI]
    if hand_pending:
        raise Refused("multi-statement guards must be wrapped by hand BEFORE --apply: "
                      + ", ".join(hand_pending))
    if len(plans) != rw_before["pending"]:
        raise Refused(f"{len(plans)} plans for {rw_before['pending']} pending rewritable scripts")

    snapshot = {p.relative_to(root).as_posix(): p.read_bytes() for p in population(root)}
    for p in plans:
        (root / p["path"]).write_text(p["text"], encoding="utf-8")
    _print_changes(plans, "rewritten", out)

    # Re-census FROM DISK. A just-rewritten file's original dialect can no longer be
    # read off its guard, so an interim manifest carries the plan's dialect; the final
    # manifest is then derived from the live census and must re-derive identically.
    planned = {p["path"]: p["dialect"] for p in plans}
    prior = _load_json(manifest_path) if manifest_path.is_file() else None
    interim = [r for r in (prior or {}).get("scripts") or [] if r.get("path") not in planned]
    interim += [{"path": rel, "original_dialect": d} for rel, d in planned.items()]
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({"scripts": interim}), encoding="utf-8")
    after = census(root, manifest_path)
    after_table = reconcile(after["rows"])
    manifest = build_manifest(after["rows"])
    manifest_path.write_text(_manifest_text(manifest), encoding="utf-8")

    problems = []
    changed = {rel for rel, raw in snapshot.items() if (root / rel).read_bytes() != raw}
    if changed != set(planned):
        problems.append(f"changed files differ from the plan: {sorted(changed ^ set(planned))}")
    for d in REWRITABLE + (MULTI,):
        if after_table[d]["pending"]:
            problems.append(f"{d}: {after_table[d]['pending']} still unwrapped")
    rewritten_ok = sum(1 for r in after["rows"] if r["path"] in planned and r["status"] == "wrapped"
                       and r["wrapped_kind"] == EXPECTED_WRAPPED_KIND[planned[r["path"]]])
    if rewritten_ok != len(planned):
        problems.append(f"{len(planned) - rewritten_ok} rewritten files do not re-parse as wrapped")
    final = census(root, manifest_path)
    if _manifest_text(build_manifest(final["rows"])) != manifest_path.read_text(encoding="utf-8"):
        problems.append("manifest does not re-derive from the live census")
    print("AFTER", file=out)
    rw_after = _print_table(after_table, out)
    _print_born(final["born"], out)
    print(f"files changed: {len(changed)} (planned {len(planned)}); "
          f"files with other than exactly one rewrite: 0", file=out)
    print(f"manifest written: {_rel(root, manifest_path)}", file=out)
    if problems:
        print("VERIFY FAILED: " + "; ".join(problems), file=out)
        return 1
    print(f"VERIFIED: {rw_after['wrapped']} of {rw_after['census']} rewritable wrapped "
          f"({len(plans)} by this run, {rw_before['wrapped']} already by hand), "
          f"{after_table[MULTI]['wrapped']} of {after_table[MULTI]['census']} multi-statement by hand, "
          f"{after_table[NOGUARD]['census']} named exceptions; "
          f"{manifest['counts']['wrapped']} wrapped + {manifest['counts']['named_exceptions']} named "
          f"= {manifest['population_size']}", file=out)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Self-verifying main-guard codemod (f015cb578f43).")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true",
                      help="census, reconcile to the locked counts and plan every rewrite; write nothing")
    mode.add_argument("--apply", action="store_true",
                      help="rewrite the pending guards, write the manifest, re-verify from disk")
    ap.add_argument("--root", default=str(ROOT_DEFAULT), help="studio root (default: this checkout)")
    ap.add_argument("--manifest", default=None, help=f"manifest path (default: <root>/{MANIFEST_REL})")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    manifest_path = Path(args.manifest) if args.manifest else root / MANIFEST_REL
    try:
        return check(root, manifest_path) if args.check else apply_and_verify(root, manifest_path)
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stdout)
        return 1


if __name__ == "__main__":
    sys.exit(main())
