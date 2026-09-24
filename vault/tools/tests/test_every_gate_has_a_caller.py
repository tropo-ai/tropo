"""Every public library function is wired, or is declared unwired with a reason.

THE PATTERN THIS EXISTS TO STOP (talos-t40, 2026-08-10)
-------------------------------------------------------
Three times in one assignment I added a component and its gate, wired the
component, and left the gate as a library function that only its own tests
called. Each time the suite was fully green and the claim was unenforced:

  the trigger belt        caught by argus-a148 in review
  the wait-before-package caught by my own self-review, in the very commit that
                          fixed the trigger belt
  mutation_evidence_fields caught by the sweep that produced this file

I pinned the lesson (a2ef8240), cited it in the commit that repeated it, and
repeated it again four hours later. Writing it down demonstrably does not work.
I told Argus a third occurrence would need a structural answer rather than more
attention; this is that answer.

WHAT IT CHECKS
--------------
For each public function in the libraries this build added, either something
outside the module and outside `tests/` calls it, or it appears in
`DECLARED_UNWIRED` with a reason. The declaration is deliberate: "not yet wired,
and here is why" is a legitimate state during a staged build, while "silently
unwired" is the defect. The difference is whether a human decided.

WHY THIS IS A TEST AND NOT A LINT
---------------------------------
It has to fail the suite the moment it becomes untrue. A lint nobody runs is
exactly the same failure as a gate nobody calls.
"""

from __future__ import annotations

import ast
import re
import sys
import unittest
from functools import lru_cache
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]

#: Libraries added or substantially extended by the two-pipeline split. Scoped
#: to this build rather than every lib in the studio: a sweep that reds on
#: pre-existing helpers would be permanently red, and a permanently-red check
#: teaches the crew to ignore all checks (deb77758).
WATCHED_LIBS = (
    "release_legs.py",
    "fan_in.py",
    "ignition.py",
    "lock_transaction.py",
    "tested_tree.py",
    "release_package.py",
    "release_verify.py",
    "release_closure.py",
    # Added F1 step 3 (talos-t70): the qualification ledger is new in this
    # step and its public surface must be held to the same wiring rule.
    # release_capsule_contract.py is deliberately NOT here: six of its ten
    # public functions are wired in ways this AST scan cannot see -- four are
    # called internally (in_fan_in_era, check_build_derivation and the two the
    # run_all_* pair drive) and run_all_release_plan_checks/run_all_build_checks
    # are dispatched by string key from tropo-check-one.py:63-64. Watching it
    # would red the gate on six false positives whose only cure is six
    # DECLARED_UNWIRED entries that each say "not yet wired" about wired code --
    # a permanently-red check, which is the thing this file warns against.
    "release_qualification.py",
)

#: Public functions that are intentionally not wired yet, with the reason and
#: the stage that will wire them. Adding an entry here is a decision on the
#: record; leaving one out is the defect this file catches.
DECLARED_UNWIRED = {
    "mutation_evidence_fields": (
        "Boundary-3 ruling requires mutation evidence to carry baseline SHA, "
        "mutant diff hash, and red/green verdicts. Nothing EMITS mutation "
        "evidence yet — that arrives with the Stage-7 crash/mutation suites — so "
        "the shape exists and has no producer. Declared rather than deleted "
        "because the ruling specifies it and Stage 7 will consume it; declared "
        "rather than left silent because a silently-unwired gate is exactly the "
        "defect this file exists to catch."
    ),
    # -- release_package.py -------------------------------------------------
    #
    # candidate_built_payload, candidate_invalidated_payload and
    # active_candidate stood here and were REMOVED by F1 S2 (talos-t69,
    # 2026-09-11): all three now have real production callers —
    # tropo-build-release.py:3726 and :3706, the supersede tool (since deleted)
    # :236, and 9e7003b1.py:1636/3236/3334/3626/3917 — so
    # `test_the_declared_exceptions_are_still_actually_unwired` was red on them.
    # A declaration that outlives its reason is a lie in the record.
    #
    # package_frozen_payload and reconcile_existing_freeze stood here next and
    # were REMOVED by F1 S6 (talos-t76, 2026-09-13), exactly as the entries
    # said they would be: the freeze step's executor
    # (the freeze door, since deleted: see the last block) built its event body through the
    # one builder (`_frozen_event_body`) and decides criterion 4 through the one
    # reconciler, because §1 binds the evaluated claim policy INTO that payload
    # and a bound fact must not have two writers' shapes.

    # -- release_verify.py, F1 S2 ------------------------------------------
    #
    # S2 is the POLICY LAYER and deliberately has no production callers of its
    # own: §1 says "Extend release_verify.py with the authoritative policy
    # function; other consumers pass the locked plan/run context rather than
    # their own lists", and those consumers are S3-S13. Wiring any of these to a
    # convenient call site now would be the gaming this file exists to catch —
    # the selection has to arrive at freeze and fire through the lock, not
    # through whichever reader was edited first. Each entry names the step.
    "qualified_instruments": (
        "The frozenset `select_instruments(qualified=...)` may be given, "
        "derived from qualification_report. F1 S6's freeze computes it from the "
        "run journal and hands it to the selector; nothing before S6 holds both "
        "the journal and the evidence resolvers, and a caller that invented the "
        "set would be the trust boundary §3 names."
    ),
    "instrument_contract_versions": (
        "The live {excludable instrument: contract version} map that §1 binds "
        "into the frozen payload so a §3 scenario strengthening cannot leave a "
        "byte-identical binding. F1 S3's lock snapshot and S6's freeze payload "
        "are the writers; it is reached internally today through "
        "ClaimSelection.as_dict, which those two steps call."
    ),
    # assert_policy_unchanged stood here and was REMOVED by F1 S6 (talos-t76,
    # 2026-09-13): the freeze's retry pass now calls it against the policy the
    # active package_frozen carries, which is the "S6's re-freeze path calls it
    # on retry" half of its own entry. The fire (S7) is its second caller and
    # is not built yet; that half is named in the S7 seam test, not here, since
    # this file can only say whether a function has a caller at all.

    # -- orphaned by the deletion of the old release path, f015578a82ba ------
    #
    # 2026-09-20, argus-a189. THIS GATE FOUND THESE FOUR, not the deletion's own
    # inventory: the freeze door (the old release path's freeze tool) was deleted
    # whole as a tool "with no live reader", and it was the ONLY production
    # caller of all four (measured on the untouched baseline 50eb8d546: :580,
    # :504, :537/:544, :396). Their libraries, release_package.py and
    # release_verify.py, are UNSURE in the G136 inventory, and Mike ruled the
    # UNSURE lines out of that spec's scope, so they are declared here rather
    # than deleted there. Each goes when its library is walked (Tier C).
    "package_frozen_payload": (
        "The one builder of the package_frozen event body. Its only production "
        "caller was the freeze door, deleted with f015578a82ba. The new release "
        "program (tropo-release-folder.py) freezes nothing in a run journal. "
        "Delete with release_package.py's Tier C walk."
    ),
    "reconcile_existing_freeze": (
        "Criterion 4's one reconciler (same bytes on retry). Only the freeze "
        "door called it; deleted with f015578a82ba. Delete with "
        "release_package.py's Tier C walk."
    ),
    "verdict_summary": (
        "Formats the per-instrument verdicts inside the freeze door's two "
        "refusal sentences. Only the freeze door called it; deleted with "
        "f015578a82ba. Delete with release_verify.py's Tier C walk."
    ),
    "assert_policy_unchanged": (
        "The between-lock-and-freeze control. Its one caller was the freeze "
        "door's retry pass; the fire door (its planned second caller) was never "
        "built and the old fire path left with f01509d2252a AC9. Delete with "
        "release_verify.py's Tier C walk."
    ),
}

#: Not gates: pure formatting and construction helpers whose only job is to
#: return a value to a caller in the same module.
EXEMPT_PREFIXES = ("render_",)


def _public_functions(path: Path) -> list:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n.name for n in tree.body
            if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]


@lru_cache(maxsize=None)
def _production_sources() -> tuple:
    """Every production .py in the tree, read ONCE, as (basename, text) pairs.

    Same selection the per-call walk made — everything under vault/tools and
    .tropo that is not in a tests/ path — hoisted out of `_called_outside`
    because that function is asked the same question hundreds of times in one
    run: once per watched public function, and then once per function in a
    watched module while computing that module's entry points. At 280 files and
    9MB the walk was 0.2s and the file ran in five and a half minutes; the
    declarations this build adds would have multiplied that by the size of
    DECLARED_UNWIRED. Nothing about WHAT is scanned changes — the tree does not
    move during a run, so reading it once and reading it n times give the same
    answer, and a check too slow to run is a check nobody runs (deb77758).
    """
    sources = []
    for base in (TOOLS, ROOT / ".tropo"):
        if not base.is_dir():
            continue
        for candidate in sorted(base.rglob("*.py")):
            if "tests" in candidate.parts:
                continue
            try:
                sources.append((candidate.name,
                                candidate.read_text(encoding="utf-8",
                                                    errors="replace")))
            except OSError:
                continue
    return tuple(sources)


@lru_cache(maxsize=None)
def _called_outside(name: str, defining_lib: str) -> bool:
    """Called from production code that is neither its own module nor a test."""
    pattern = re.compile(rf"\b{re.escape(name)}\s*\(")
    for filename, text in _production_sources():
        if filename == defining_lib:
            continue
        if pattern.search(text):
            return True
    return False


@lru_cache(maxsize=None)
def _internal_call_graph(path: Path) -> dict:
    """Which functions each function in this module calls."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    graph: dict = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        called = set()
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call):
                func = inner.func
                if isinstance(func, ast.Name):
                    called.add(func.id)
                elif isinstance(func, ast.Attribute):
                    called.add(func.attr)
        graph[node.name] = called
    return graph


@lru_cache(maxsize=None)
def _import_time_references(path: Path) -> set:
    """Function names referenced outside any function body — decorators,
    default factories, module-level tables. These run at import."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    inside_functions = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for inner in ast.walk(node):
                inside_functions.add(id(inner))
    referenced = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and id(node) not in inside_functions:
            referenced.add(node.id)
    return referenced


def _has_production_caller(name: str, defining_lib: str) -> bool:
    """Is this function REACHABLE from production?

    Directly called from outside, or called — possibly transitively — by
    something in its own module that is. Internal composition is not the defect
    this file hunts: `resolve_leg` being invoked only by the wired
    `assert_ready_to_freeze` is good design, not a dangling gate. What matters is
    whether any production path reaches it at all.

    My first version asked "is it called outside its own module", which flagged
    eight correctly-wired functions. A check that reds on correct code is worse
    than none — it is the permanently-red check deb77758 warns teaches the crew
    to ignore every check.
    """
    if _called_outside(name, defining_lib):
        return True
    path = TOOLS / "lib" / defining_lib
    if not path.is_file():
        return False

    graph = _internal_call_graph(path)
    entry_points = {fn for fn in graph if _called_outside(fn, defining_lib)}
    # Names referenced at MODULE or CLASS level are roots too: they execute at
    # import. `current_lock_token` is a dataclass `default_factory=` — a
    # reference, never a call inside a function body — so a call-graph alone
    # reported it unwired when it runs on every LockPlan construction.
    entry_points |= _import_time_references(path)
    seen, frontier = set(), list(entry_points)
    while frontier:
        current = frontier.pop()
        if current in seen:
            continue
        seen.add(current)
        frontier.extend(graph.get(current, ()))
    return name in seen


class EveryGateIsWiredOrDeclared(unittest.TestCase):

    def test_no_public_function_is_silently_unwired(self) -> None:
        unwired = []
        for lib_name in WATCHED_LIBS:
            path = TOOLS / "lib" / lib_name
            if not path.is_file():
                continue
            for name in _public_functions(path):
                if name.startswith(EXEMPT_PREFIXES) or name in DECLARED_UNWIRED:
                    continue
                if not _has_production_caller(name, lib_name):
                    unwired.append(f"{lib_name}::{name}")

        self.assertEqual(
            unwired, [],
            "these public functions have no production caller — only tests "
            f"invoke them: {unwired}. A helper nobody calls is not a gate, "
            "however well tested. Either wire it, or add it to DECLARED_UNWIRED "
            "with the reason and the stage that will.")

    def test_the_declared_exceptions_are_still_actually_unwired(self) -> None:
        """A declaration that outlives its reason is a lie in the record.

        Once something IS wired, its entry must go — otherwise the list drifts
        into a permanent excuse and stops meaning anything.
        """
        stale = []
        for name in DECLARED_UNWIRED:
            for lib_name in WATCHED_LIBS:
                path = TOOLS / "lib" / lib_name
                if path.is_file() and name in _public_functions(path):
                    if _has_production_caller(name, lib_name):
                        stale.append(f"{lib_name}::{name}")
        self.assertEqual(
            stale, [],
            f"these are declared unwired but now HAVE production callers: {stale}. "
            "Remove them from DECLARED_UNWIRED.")

    def test_every_declaration_carries_a_real_reason(self) -> None:
        """An entry with an empty or perfunctory reason is a checkbox."""
        for name, reason in DECLARED_UNWIRED.items():
            with self.subTest(function=name):
                self.assertGreater(
                    len(reason), 120,
                    f"{name}'s declaration does not explain why it is unwired or "
                    "what will wire it")

    def test_the_check_can_actually_fail(self) -> None:
        """The control, and the one that matters most here.

        This whole file guards against a check that passes while proving
        nothing — so it must demonstrate it can detect the condition. A name
        that exists nowhere in production must read as unwired.
        """
        self.assertFalse(
            _has_production_caller("a_function_that_does_not_exist_anywhere", "none.py"),
            "the caller-detection returns True for a name that does not exist; "
            "it would pass everything")
        self.assertTrue(
            _has_production_caller("assert_ready_to_freeze", "release_legs.py"),
            "the caller-detection cannot see a function that IS wired; it would "
            "red on correct code")


if __name__ == "__main__":
    unittest.main()
