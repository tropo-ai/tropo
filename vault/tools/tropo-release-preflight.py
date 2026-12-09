#!/usr/bin/env python3
"""---
uid: 5cf1a2b7
type: tool
name: tropo-release-preflight
title: tropo-release-preflight.py — run the release gates for one boundary
status: active
owner: talos
extraction_scope: ship
schema_version: 2
created: '2026-08-16'
created_by: talos-t44
built_under: '2fae6312'
---

tropo-release-preflight.py — run the release gates for one boundary.

Dev-spec 2fae6312 (locked), implementation step 3. The thin CLI adapter over
`lib/release_gates.py`, in the same shape as the saga's CLI adapters: the
module owns the vocabulary and the scheduling, this file owns argument
handling, evidence placement, and the exit contract.

    python3 vault/tools/tropo-release-preflight.py --phase lock-static \\
        --run-dir playbook-runs/<release-run>/

WHAT THE EXIT CODE MEANS. The point of the registry is that a failure is
classified, so the exit code is too:

    0  every gate that spoke at this boundary passed
    2  at least one REFUSAL — a determinate verdict; running again changes
       nothing until the world changes
    3  at least one OPERATIONAL ERROR — the gate could not reach an answer;
       this is the retryable class, and it is deliberately not 2
    4  misuse (unknown phase, unreadable run directory)

A release orchestrator can therefore branch on the class without parsing
prose, which is what makes "resume from verified world state" implementable
rather than aspirational.

THE ROSTER IS SMALL ON PURPOSE. Only gates whose production verifier exists
today are registered. Candidate identity, the four instruments, contextual
event authorization and the outward checkpoints arrive with steps 4-8 of the
spec and register here as they land. A gate is added by naming the inputs it
reads — never by naming the phase it would like to run at.
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import re
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

from lib import release_gate_inputs as gate_inputs  # noqa: E402
from lib import build_guards  # noqa: E402
from lib import release_capsule_contract as contract  # noqa: E402
from lib.release_gates import (  # noqa: E402
    PHASES,
    VERDICT_ERROR,
    VERDICT_PASS,
    VERDICT_REFUSED,
    VERDICT_SKIPPED,
    Gate,
    GateOutcome,
    GateRegistry,
    ReleaseGateError,
    evidence_row,
    first_evaluable_phase,
    write_evidence,
)

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_OPERATIONAL = 3
EXIT_MISUSE = 4


def _load_validator():
    """The validator is a script, not a module; load it by path."""
    spec = importlib.util.spec_from_file_location(
        "tropo_validate_for_preflight", TOOLS / "tropo-validate.py"
    )
    if spec is None or spec.loader is None:
        raise ReleaseGateError("could not load tropo-validate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _load_commit_rows():
    """The one commit-backed row provider, loaded ONLY when --governed-uids-from-commit
    is passed (AC11 condition b: derivation goes through CommitRowSource, never a second
    implementation; condition a: no flag, no import, no git).

    Deliberately not a module-level import. `lib/commit_rows` runs git and loads the index
    tool, and this file is imported by callers that pass no flag and may sit in a tree with
    no git at all — paying that cost, or that failure, for a feature nobody asked for is
    how an optional flag stops being optional.
    """
    spec = importlib.util.spec_from_file_location(
        "commit_rows_for_preflight", TOOLS / "lib" / "commit_rows.py")
    if spec is None or spec.loader is None:
        raise ReleaseGateError("could not load lib/commit_rows.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _ship_python_floor(context: Dict[str, Any]) -> GateOutcome:
    """Shipped Python must run on the oldest interpreter a Studio presents.

    A lock-static gate in the exact sense the spec means: it reads the source
    tree, which exists before anything is built, so there is no honest reason
    for it to first speak after the package is published.
    """
    vault = Path(_tree(context, "source_tree"))
    try:
        validator = _load_validator()
        findings, checked, defects = validator.check_ship_python_interpreter_floor(vault)
    except Exception as exc:  # noqa: BLE001 — classified, not swallowed
        return GateOutcome(
            gate_id="ship-python-floor",
            verdict=VERDICT_ERROR,
            detail="could not evaluate: %s: %s" % (type(exc).__name__, exc),
        )
    evidence = {"tools_checked": checked, "defects": defects, "findings": findings[:20]}
    if defects:
        return GateOutcome(
            gate_id="ship-python-floor",
            verdict=VERDICT_REFUSED,
            detail="%d shipped tool(s) would not run on Python 3.9" % defects,
            evidence=evidence,
        )
    return GateOutcome(
        gate_id="ship-python-floor",
        verdict=VERDICT_PASS,
        detail="%d shipped tool(s) run on the oldest supported interpreter" % checked,
        evidence=evidence,
    )


# --------------------------------------------------------------------------- #
# pre-outward-fire — S3 AC1 (176a8995)                                         #
# --------------------------------------------------------------------------- #

#: S3 AC1 (176a8995): every precondition the fire enforces, declared HERE so
#: there is ONE roster — `tropo-publish-release.py preflight` and the fire's
#: own pre-confirm pass both run this phase through this registry. Each row is
#: (gate_id, refusal_class, required_inputs, description); the description
#: names the cmd_fire refusal the gate pre-empts, because v1.90 met each of
#: them AFTER Mike typed y (62deeec1). The verifiers are supplied by the
#: publisher: every gate reads the publisher's staged world (publish-state.json,
#: the staged clone, the AC7 receipt set, its credentials), which this CLI has
#: no honest way to reach on its own — so `build_registry()` without them
#: registers none of these, and `--list` says so rather than listing gates that
#: cannot speak here.
PRE_OUTWARD_FIRE_ROSTER = (
    ("fire-staged-state", "stale-stage",
     ("version_string", "staged_release_commit", "staged_site_commit"),
     "the staged clone exists and its HEAD is the staged_sha "
     "(cmd_fire: STALE-STAGE, exit 7)"),
    ("fire-remote-identity", "remote-not-pinned",
     ("remote_identity", "staged_site_commit"),
     "the release remote is the pinned one and the staged clone's origin "
     "names it (cmd_fire exits 3 / 7)"),
    ("fire-transport", "transport-unproven",
     ("remote_identity", "provider_reachability"),
     "read-only `git ls-remote` reaches the pinned remote without a prompt, "
     "and an http(s) remote has a non-interactive credential (v1.90: "
     "'Username for https://github.com', 120s, after the confirm — S3 AC2)"),
    # f01509d2252a AC9: fire-proof replaces fire-receipt-set, fire-authorization and
    # fire-scorecard-inputs (Mike, "Q1. Yes", via Argus A183, 2026-09-17).
    ("fire-proof", "release-proof-refused",
     ("frozen_package", "version_string"),
     "tropo-release-folder.py --verify re-exports release_commit, re-runs every "
     "check on the release folder's zip and matches release-proof.json"),
    ("fire-package-asset", "package-asset-missing",
     ("frozen_package",),
     "the zip is in the release folder and its sealed briefing notes name this "
     "version (cmd_fire exits 9 / 11)"),
    ("fire-release-entry", "release-entry-missing",
     ("version_string", "staged_release_commit"),
     "a type:release entry for this version exists for the shipped flip and "
     "the update manifest (cmd_fire exit 11)"),
    ("fire-gh-auth", "provider-credentials",
     ("provider_credentials",),
     "`gh auth status` is green for the release host, so `gh release create` "
     "will not refuse (cmd_fire exit 10)"),
    ("fire-supabase-credentials", "provider-credentials",
     ("provider_credentials",),
     "the Supabase URL and secret resolve (env or tropo-app/.env.local), so "
     "the zip + update-manifest upload will not refuse (cmd_fire exit 11)"),
    ("fire-badge-target", "badge-target-unreachable",
     ("provider_reachability",),
     "the website badge's deploy remote (S3 AC4 adapter) answers a read-only "
     "`git ls-remote` without a prompt, so the badge push will not hang"),
)


# ---------------------------------------------------------------------------
# Stream 1 AC1 (5b608d28): the governance preconditions, registered as gates.
#
# Every row below is a refusal v1.91 discovered ONE AT A TIME, from inside the
# build, after the run had started. Each one was knowable before anything ran:
# their inputs are all planning facts, so the registry computes every one of
# them to lock-static. That is the whole point — a gate does not choose its
# boundary, and these could not have chosen a later one.
#
# The retro's Action 1 in one table. The observations note (56158edc §C1) asked
# for exactly this and called it "a release-readiness check that runs before the
# technical preflight and asserts the GOVERNANCE preconditions".
# ---------------------------------------------------------------------------

LOCK_STATIC_GOVERNANCE_ROSTER = (
    ("lock-plan-record", "release-plan-absent",
     ("release_plan",),
     "a release-plan record exists and is locked — v1.91 had none, and nothing "
     "said so until stage and fire could not resolve an activation (56158edc C1)"),
    ("lock-ratchet-targets", "ratchet-targets-empty",
     ("release_plan",),
     "the plan declares its ratchet targets; an empty declaration refused the "
     "BUILD in v1.91 although the produced bytes would have been identical"),
    ("lock-members-terminal", "member-not-done",
     ("fan_in_manifest", "member_states"),
     "every fan-in member is at a terminal done state before the plan locks; "
     "unsettled legs refused the build rather than the publish decision"),
    ("lock-criteria-readable", "criteria-not-where-the-gesture-reads",
     ("fan_in_manifest", "governed_index"),
     "every fan-in dev-spec carries acceptance_criteria where the lock gesture "
     "reads them; all four v1.91 specs carried theirs in the BODY and the "
     "gesture reads frontmatter, which is 29506520 AC8's whole subject"),
    ("lock-verify-commands-runnable", "verify-command-unrunnable",
     ("fan_in_manifest", "shipped_tool_corpus"),
     "every acceptance verify command names a target that exists; three locked "
     "v1.91 commands were placeholders and were only discovered at verification"),
    ("lock-target-release-current", "target-release-already-shipped",
     ("fan_in_manifest", "governed_index", "version_string"),
     "no fan-in member targets a release that already shipped; six specs sat "
     "locked against shipped versions, oldest 47 days, and nothing reported it"),
)


def _plan_frontmatter(context: Dict[str, Any]) -> Dict[str, Any]:
    """The release plan as data, or {} when it cannot be read.

    Callers distinguish "cannot see" from "is wrong": an unreadable plan is an
    operational error, never a refusal. "I cannot see" is never "you are wrong".
    """
    plan = context.get("release_plan")
    if isinstance(plan, dict):
        return plan
    return {}


def _governance_outcome(gate_id: str, failures: List[str], subject: str) -> GateOutcome:
    """One shape for all six: name every failure, never only the first."""
    if failures:
        return GateOutcome(
            gate_id=gate_id,
            verdict=VERDICT_REFUSED,
            detail="%s: %s" % (subject, "; ".join(failures)),
            evidence={"failures": list(failures), "count": len(failures)},
        )
    return GateOutcome(gate_id=gate_id, verdict=VERDICT_PASS)


def _lock_plan_record(context: Dict[str, Any]) -> GateOutcome:
    fm = _plan_frontmatter(context)
    if not fm:
        return GateOutcome(
            gate_id="lock-plan-record", verdict=VERDICT_ERROR,
            detail="the release plan could not be read as a record",
        )
    failures = []
    if not fm.get("uid"):
        failures.append("the plan record names no uid")
    # The capsule's enum, ONE declared set (lib/release_capsule_contract.PLAN_STATUSES).
    # This gate carried its own hand list of three states (locked, active, design), which lacked
    # `specify` -- the plan's correct post-walk state -- and refused Mike's v1.95
    # ignition on it. Two readers of one fact, one of them wrong (talos-t63, 2026-09-06,
    # f015ef8ff398 step 2).
    status = str(fm.get("status") or "").strip().lower()
    if status not in contract.PLAN_STATUSES:
        failures.append("plan status is %r, not a plan state (%s)"
                        % (fm.get("status"), "/".join(sorted(contract.PLAN_STATUSES))))
    return _governance_outcome("lock-plan-record", failures, "release plan")


def _lock_ratchet_targets(context: Dict[str, Any]) -> GateOutcome:
    fm = _plan_frontmatter(context)
    if not fm:
        return GateOutcome(
            gate_id="lock-ratchet-targets", verdict=VERDICT_ERROR,
            detail="the release plan could not be read as a record",
        )
    targets = fm.get("ratchet_targets")
    failures = []
    if targets is None:
        failures.append("ratchet_targets is undeclared")
    elif isinstance(targets, (list, tuple)) and not targets:
        failures.append("ratchet_targets is declared but empty")
    return _governance_outcome("lock-ratchet-targets", failures, "ratchet targets")


def _lock_members_terminal(context: Dict[str, Any]) -> GateOutcome:
    members = context.get("fan_in_manifest") or []
    states = context.get("member_states") or {}
    if not isinstance(states, dict):
        return GateOutcome(
            gate_id="lock-members-terminal", verdict=VERDICT_ERROR,
            detail="member_states is not a mapping",
        )
    failures = [
        "%s is %r" % (uid, states.get(uid))
        for uid in members
        if str(states.get(uid) or "") != "done"
    ]
    return _governance_outcome("lock-members-terminal", failures, "fan-in members")


def _index_cannot_answer(gate_id: str, members, index) -> "GateOutcome | None":
    """The refusal a gate owes when the index cannot answer for its members.

    f015bda876ac item 2. Three gates in this file read `index.get(uid) or {}`
    and then judge the result. On an absent or partial index every one of them
    finds nothing to object to and PASSES with an empty detail — measured by
    argus-a189 in a worktree with no derived index, where the same command that
    REFUSES on main (a member targets a shipped release, exit 2) passed, and the
    exit moved 2 -> 3. `test_release_gate_inputs_v192` caught the exit code;
    nothing caught the vacuous PASS.

    ONE HELPER, THREE CALLERS, because three copies of this refusal is how two
    of them drift back. Returns a GateOutcome to return immediately, or None
    when the index can genuinely answer.

    The `or {}` idiom is what made it invisible: an absent index becomes a dict,
    satisfying every isinstance guard, and each later lookup returns nothing to
    compare. Empty-state class (f01537fce4f1) — "there was nothing to check" and
    "I could not look" printing the same thing.
    """
    if not isinstance(index, dict):
        return GateOutcome(gate_id=gate_id, verdict=VERDICT_ERROR,
                           detail="governed_index is not a mapping")
    if not members:
        return None          # nothing to look up; genuinely nothing to judge
    if not index:
        return GateOutcome(
            gate_id=gate_id, verdict=VERDICT_ERROR,
            detail=("the governed index is empty, so no member could be read; "
                    "this is 'could not look', never a pass (f015bda876ac). "
                    "Build the index and re-run."))
    unseen = [uid for uid in members if not isinstance(index.get(uid), dict)]
    if unseen:
        return GateOutcome(
            gate_id=gate_id, verdict=VERDICT_ERROR,
            detail=("no governed index row for %s, so they could not be read; "
                    "this is 'could not look', never a pass (f015bda876ac)"
                    % ", ".join(sorted(unseen)[:8])))
    return None


def _lock_criteria_readable(context: Dict[str, Any]) -> GateOutcome:
    members = context.get("fan_in_manifest") or []
    index = context.get("governed_index") or {}
    blocked = _index_cannot_answer("lock-criteria-readable", members, index)
    if blocked is not None:
        return blocked
    failures = []
    for uid in members:
        row = index.get(uid) or {}
        if row.get("type") != "dev-spec":
            continue
        if not row.get("acceptance_criteria"):
            failures.append("%s carries no acceptance_criteria in frontmatter" % uid)
    return _governance_outcome("lock-criteria-readable", failures, "acceptance criteria")


#: v1.95 Spine B, plan-owner ruling 2026-09-05 (metis-g121, verbatim "REFUSE"):
#: an unresolvable `python3 -m unittest` id is the SAME defect as a missing path
#: in another notation, and whether an id resolves is mechanically decidable —
#: which is where Mike's 2026-09-01 rule allows a refusal rather than a warning.
#: Her harm, in her sentence: a spec whose declared verification surface does not
#: exist can be closed and locked carrying a criterion nobody can ever run, and
#: the plan's Definition of Done becomes a false claim at fire.
#:
#: Resolution is STATIC — ast.parse, never import. Importing a test module to
#: check a name would execute it, at lock, on the plan owner's tree.

def _unittest_ids(command: str) -> list:
    """The dotted ids a `python3 -m unittest ...` command names."""
    tokens = command.split()
    if "unittest" not in tokens:
        return []
    ident = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$")
    found = []
    for token in tokens[tokens.index("unittest") + 1:]:
        if token.startswith("-"):
            continue
        if not ident.match(token):
            break   # the command ended; prose follows ("then on the v1.95 run:")
        found.append(token)
    return found


def _unresolvable_id(root: Path, dotted: str):
    """None if the id resolves in this tree, else a one-line reason."""
    parts = dotted.split(".")
    rest = None
    for cut in range(len(parts), 0, -1):
        candidate = root.joinpath(*parts[:cut]).with_suffix(".py")
        if candidate.is_file():
            rest = parts[cut:]
            break
    if rest is None:
        return "no module file for %s" % dotted
    if not rest:
        return None
    try:
        tree = ast.parse(candidate.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError as exc:
        return "%s does not parse (%s)" % (candidate.name, exc.msg)
    node = tree
    for name in rest:
        found = None
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) \
                    and child.name == name:
                found = child
                break
        if found is None:
            # An inherited member is legitimate: a TestCase subclass may declare
            # none of the methods it runs. Only an unresolvable name on a class
            # with NO bases is decidably absent.
            if isinstance(node, ast.ClassDef) and node.bases:
                return None
            return "%s has no %s" % (candidate.name, name)
        node = found
    return None


def _command_segments(root: Path, command: str):
    """(kind, text, cwd) for each `&&` / `;` segment of a verify command, tracking `cd`.

    f015d78d8cea (metis-g142, 2026-09-20; cured by argus-a189). This gate resolved every
    unittest id and every path against the STUDIO ROOT, and never read the `cd` in front of
    the command. So `cd vault/tools && python3 -m unittest tests.X` was checked for
    `<root>/tests/X.py` while the module sat at `<root>/vault/tools/tests/X.py`: she ran the
    v1.100 lock check and ELEVEN of its twenty reported failures were false — modules on
    disk, running green — sitting indistinguishably among nine true ones. The fourth reader
    of one convention change (see tropo-lock-release-plan.py on filenames); this one is about
    working directories.

    THE PATH RULE, CORRECTED THE SAME DAY IT WAS WRITTEN. This paragraph said the path rule
    was "not too loose: a path that exists in neither place still refuses (the v1.100 list's
    `vault/lists/example.jsonl`)", and metis-g142 agreed. Neither of us had RUN that
    criterion. She did: `git check-attr merge -- vault/lists/example.jsonl` takes a PATTERN,
    prints exactly what its evidence says, exits 0, and the file never has to exist. The
    example offered as proof the rule was safe was the rule's own false red. The rule is now
    in `_programs_and_path_arguments`: an id and a PROGRAM resolve strictly, because those
    are decidable; an ARGUMENT is found here or at the root, or is SAID and not refused.

    `cwd` is None once it stops being decidable: a parameterised (`<scratch>`, `$VAR`),
    absolute or home-relative `cd`. The caller EMITS that as a skip; it never reads an
    undecidable directory as a pass, and never guesses one.

    Splitting on `;` also ends a vacuous pass this gate had: `... Real.test_present; then on
    the v1.95 run` left the `;` glued to the id, the id pattern did not match, ZERO ids were
    found, and the criterion passed with nothing resolved.
    """
    cwd = root
    for text in re.split(r"&&|;", command):
        moved = re.match(r"^\s*cd\s+(\S+)\s*$", text)
        if not moved:
            yield "run", text, cwd
            continue
        target = moved.group(1).strip("'\"")
        if cwd is None or "<" in target or "$" in target or target.startswith(("/", "~")):
            cwd = None
        else:
            cwd = cwd / target
        yield "cd", target, cwd


#: Interpreters whose FIRST non-flag word is the program they run. `-m` (a module, which the
#: test-id check resolves) and `-c` (inline code) name no program file.
_PYTHON_WORD = re.compile(r"^python[0-9.]*$")
_SHELL_WORDS = frozenset({"bash", "sh", "zsh"})
#: python flags that consume the NEXT word, so it is never mistaken for the program.
_PYTHON_FLAGS_WITH_VALUE = frozenset({"-X", "-W"})
#: `python3 -m <these>` RUN the `.py` paths they are handed; see the note where it is used.
_TEST_RUNNER_MODULES = frozenset({"pytest", "unittest"})


def _programs_and_path_arguments(text: str):
    """What one command segment RUNS, and the path-like words it is merely HANDED.

    `(programs, arguments)`. A program is judged strictly by the caller; an argument is not.

      * `python3 [flags] X ...`, `bash [flags] X ...`  -> X is the program
      * `some/dir/tool ...`, `N/A — prose`             -> the command word itself, because
        a word with a slash in command position is executed as a path (and that is what
        keeps `N/A` refusing on an automated criterion)
      * `python3 -m ...`, `python3 -c ...`, `bash -c ...`, `git ...`, `grep ...`, prose
        (`then on the v1.95 run ...`)                  -> no program file to check
      * `env [-u NAME] [NAME=value] <command>`         -> the wrapper is looked through
      * `a | b`                                        -> each side is its own command

    Every other word is an argument. Those that look like paths come back decomposed on
    wrapper punctuation, NOT by pairing quotes: `"rows=open('p')"` nests them, and a
    paired regex once captured `rows=open(` and `)` while never seeing the path.
    """
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars="|")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:            # an unbalanced quote: prose, or a line we cannot parse
        words = text.split()
    commands, current = [], []
    for word in words:
        if word and set(word) <= {"|"}:
            commands.append(current)
            current = []
        else:
            current.append(word)
    commands.append(current)

    programs, arguments = [], []
    for command in commands:
        rest = list(command)
        while rest and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", rest[0]):
            rest.pop(0)                                  # NAME=value prefixes
        if rest and rest[0] == "env":
            rest.pop(0)
            while rest and (rest[0].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", rest[0])):
                flag = rest.pop(0)
                if flag == "-u" and rest:
                    rest.pop(0)
        if not rest:
            continue
        head, tail = rest[0], rest[1:]
        program = None
        if _PYTHON_WORD.match(head) or head in _SHELL_WORDS:
            is_python = bool(_PYTHON_WORD.match(head))
            while tail:
                word = tail[0]
                if word in ("-m", "-c"):
                    break                                # a module or inline code: no file
                if is_python and word in _PYTHON_FLAGS_WITH_VALUE:
                    tail = tail[2:]
                    continue
                if word.startswith("-"):
                    tail = tail[1:]
                    continue
                program, tail = word, tail[1:]
                break
        elif "/" in head:
            program = head
        if program is not None:
            programs.append(program)
        # A TEST RUNNER RUNS THE FILES IT IS HANDED. `python3 -m pytest -q tests/test_x.py` and
        # `python3 -m unittest tests/test_x.py` name no program file after `python3`, yet the
        # path IS what runs: handed a file that is not there, pytest reports "no tests ran"
        # and a criterion passes on nothing. Found the same night this rule was written, by a
        # kept test (`test_corpus_root_makes_real_targets_resolve`) on a branch that had really
        # deleted a suite a done spec names. So for these two modules a `.py` path word is a
        # PROGRAM. Dotted ids stay with the test-id check; every other `-m` module's words
        # stay arguments.
        runs_its_paths = (bool(_PYTHON_WORD.match(head)) and len(tail) >= 2 and tail[0] == "-m"
                          and tail[1] in _TEST_RUNNER_MODULES)
        for raw in tail:
            if runs_its_paths and raw.endswith(".py") and not raw.startswith("-"):
                programs.append(raw)
                continue
            # A quoted argument arrives as ONE word with its spaces (`bash -c "ls a/b"`).
            for token in re.split(r"""['"()`,;\[\]{}\s]+""", raw):
                if "/" in token and not token.startswith("-"):
                    arguments.append(token)
    return programs, arguments


def _lock_verify_commands_runnable(context: Dict[str, Any]) -> GateOutcome:
    members = context.get("fan_in_manifest") or []
    index = context.get("governed_index") or {}
    root = Path(str(context.get("shipped_tool_corpus") or "."))
    blocked = _index_cannot_answer("lock-verify-commands-runnable", members, index)
    if blocked is not None:
        return blocked
    failures = []
    skipped_manual = []
    skipped_peer_review = []
    skipped_placeholders = []
    unresolved_arguments = []
    for uid in members:
        row = index.get(uid) or {}
        for crit in (row.get("acceptance_criteria") or []):
            if not isinstance(crit, dict):
                continue
            verify = crit.get("verify") or {}
            # A MANUAL criterion's `command` is prose by the capsule's own design
            # ("recorded at lock / walk"), not a shell line. Reading its slashes as
            # paths refused the v1.94 lock on 5854773a AC6 ("Mike's one-word
            # keep/suppress recorded here"). Skip it -- and EMIT the skip, so a
            # gate that evaluated nothing cannot read as a gate that passed
            # (2026-09-03, metis-g118; Talos owns this tool and was told).
            if str(verify.get("method") or "").strip().lower() == "manual":
                skipped_manual.append("%s %s" % (uid, crit.get("id") or "?"))
                continue
            # The dev-spec capsule also declares peer-review procedures,
            # including "N/A — <reason>". They are not shell commands either.
            # This records classification only, never successful verification.
            if str(verify.get("method") or "").strip().lower() == "peer-review":
                skipped_peer_review.append("%s %s" % (uid, crit.get("id") or "?"))
                continue
            command = str(verify.get("command") or "")
            # A verify command is a SHELL LINE, not a path list. Reading each
            # raw whitespace token as a path made this gate refuse two TRUE rows
            # at the v1.95 ignition: AC6's token is the literal
            # `open('vault/00-index.jsonl')` — a valid `python -c`, and the file
            # is on disk — and AC5's is `vault/pipeline-runs/<v195-run>`, a
            # declared placeholder for a folder that cannot exist before the run
            # is created. Mike 2026-09-01: a gate asserts only what is
            # mechanically decidable; everything else warns.
            # (argus-a172 + metis-g121, 2026-09-05.)
            for kind, text, cwd in _command_segments(root, command):
                if kind == "cd":
                    if cwd is None:
                        skipped_placeholders.append(
                            "%s %s cd %s (working directory not decidable; what follows "
                            "it is NOT resolved)" % (uid, crit.get("id") or "?", text))
                    elif not cwd.is_dir():
                        failures.append(
                            "%s %s changes directory to %s, which does not exist"
                            % (uid, crit.get("id") or "?", text))
                    continue
                if cwd is None:
                    continue   # said once, on the cd that made it undecidable
                for dotted in _unittest_ids(text):
                    why = _unresolvable_id(cwd, dotted)
                    if why:
                        failures.append(
                            "%s %s names test id %s, which does not resolve (%s)"
                            % (uid, crit.get("id") or "?", dotted, why))
                # THE RULE, re-decided on evidence (argus-a189, 2026-09-20, f015d78d8cea):
                # THIS GATE CHECKS WHAT A COMMAND RUNS, NEVER WHAT IT IS HANDED.
                #
                # It used to require every slash-bearing token to exist. That rule has now
                # refused four TRUE criteria at four release gates and caught no bad one that
                # the two checks below do not also catch: v1.94 (manual prose), v1.95 (a path
                # inside `open(...)`, and a `<placeholder>`), v1.98 (a grep pattern), and
                # v1.100 (`git check-attr merge -- vault/lists/example.jsonl`, which takes a
                # PATTERN and whose file need not exist; metis-g142 ran it). Each was patched
                # with its own exception. An ARGUMENT may be a pattern, an output, or a file
                # the command itself creates; whether it must exist is not decidable from the
                # line. A PROGRAM is decidable: `python3 X` cannot run if X is not there.
                #
                # So: the program a segment runs is judged STRICTLY (this, with the test-id
                # check above, is what catches a criterion whose suite was never written),
                # and a path-like argument that is not there is SAID, never refused, because
                # a gate that quietly evaluated nothing must not read as a gate that passed.
                # If the argument really was needed, the criterion fails loudly when it is
                # RUN, and that is a test failing, not a command that cannot run.
                programs, arguments = _programs_and_path_arguments(text)
                for token in programs:
                    if "<" in token and ">" in token:
                        skipped_placeholders.append(
                            "%s %s %s" % (uid, crit.get("id") or "?", token))
                        continue
                    if not ((cwd / token).exists() or (root / token).exists()):
                        failures.append(
                            "%s %s runs %s, which does not exist"
                            % (uid, crit.get("id") or "?", token))
                for token in arguments:
                    if "<" in token and ">" in token:
                        # A parameter, by every spec convention. EMITTED, as before.
                        skipped_placeholders.append(
                            "%s %s %s" % (uid, crit.get("id") or "?", token))
                    elif token.startswith("^"):
                        # An anchored PATTERN (the v1.98 refusal, argus-a181). EMITTED, as before.
                        skipped_placeholders.append(
                            "%s %s %s (anchored pattern)" % (uid, crit.get("id") or "?", token))
                    elif not ((cwd / token).exists() or (root / token).exists()):
                        unresolved_arguments.append(
                            "%s %s %s" % (uid, crit.get("id") or "?", token))
    outcome = _governance_outcome(
        "lock-verify-commands-runnable", failures, "verify commands")
    notes = []
    if skipped_manual:
        notes.append("%d manual criteria not evaluated (manual by declaration): %s"
                     % (len(skipped_manual), ", ".join(skipped_manual)))
    if skipped_peer_review:
        notes.append("%d peer-review criteria not evaluated (peer-review by declaration): %s"
                     % (len(skipped_peer_review), ", ".join(skipped_peer_review)))
    if skipped_placeholders:
        notes.append("%d placeholder or pattern token(s) not resolved "
                     "(parameters or anchored patterns, by declaration): %s"
                     % (len(skipped_placeholders), ", ".join(skipped_placeholders)))
    if unresolved_arguments:
        notes.append("%d path-like argument(s) that do not exist, SAID and not refused "
                     "(an argument may be a pattern, an output, or a file the command "
                     "creates; the program each command RUNS was checked): %s"
                     % (len(unresolved_arguments), ", ".join(unresolved_arguments)))
    if notes and not failures:
        outcome = GateOutcome(
            gate_id="lock-verify-commands-runnable", verdict=VERDICT_PASS,
            detail="; ".join(notes),
            evidence={"skipped_manual": list(skipped_manual),
                      "skipped_placeholders": list(skipped_placeholders),
                      **({"unresolved_arguments": list(unresolved_arguments)}
                         if unresolved_arguments else {}),
                      **({"skipped_peer_review": list(skipped_peer_review)}
                         if skipped_peer_review else {})},
        )
    elif notes:
        outcome.evidence["skipped_manual"] = list(skipped_manual)
        outcome.evidence["skipped_placeholders"] = list(skipped_placeholders)
        if unresolved_arguments:
            outcome.evidence["unresolved_arguments"] = list(unresolved_arguments)
        if skipped_peer_review:
            outcome.evidence["skipped_peer_review"] = list(skipped_peer_review)
    return outcome


def _lock_target_release_current(context: Dict[str, Any]) -> GateOutcome:
    members = context.get("fan_in_manifest") or []
    index = context.get("governed_index") or {}
    current = str(context.get("version_string") or "")
    if not isinstance(index, dict) or not current:
        return GateOutcome(
            gate_id="lock-target-release-current", verdict=VERDICT_ERROR,
            detail="need a governed index and the version being cut to compare",
        )
    # AN EMPTY INDEX IS "I COULD NOT LOOK", NOT "NOTHING IS WRONG" — f015bda876ac
    # item 2, measured by argus-a189 in a worktree with no derived index. On main
    # this same command REFUSES (a member targets a shipped release, exit 2);
    # there it found no rows, passed with an empty detail, and the command's exit
    # moved from 2 to 3. `test_release_gate_inputs_v192` caught the exit code and
    # NOTHING caught the vacuous PASS.
    #
    # The `or {}` above is what made it invisible: an absent index becomes a
    # dict, so the isinstance guard is satisfied and every later lookup returns
    # nothing to compare. Same empty-state class as item 1 (f01537fce4f1), from
    # the other end of the release.
    blocked = _index_cannot_answer("lock-target-release-current", members, index)
    if blocked is not None:
        return blocked
    # Shipped versions are DERIVED from the index this gate already declares,
    # not read from a second context key. A gate that declares one input and
    # reads another is the defect this whole stream exists to remove, and I
    # wrote one here before catching it.
    shipped = {
        str(row.get("release_version") or "")
        for row in index.values()
        if isinstance(row, dict) and row.get("type") == "release"
        and str(row.get("status") or "") == "shipped"
    } - {""}
    # THE SHIPPED SET IS THE OTHER HALF OF "COULD NOT LOOK", and it is the layer
    # under the row guard (f015bda876ac item 2). `shipped` is derived from
    # release records IN THIS INDEX. With no index file the builder synthesises
    # a row per MEMBER and nothing else, so there are no release rows at all,
    # `shipped` is empty, and no member can ever match — the gate passes having
    # compared every member against nothing.
    #
    # A member that declares a target release it cannot check is not a pass.
    targeted = [uid for uid in members
                if str((index.get(uid) or {}).get("target_release") or "")]
    if targeted and not shipped:
        return GateOutcome(
            gate_id="lock-target-release-current", verdict=VERDICT_ERROR,
            detail=("%d member(s) declare a target release but this index carries "
                    "no shipped release records to compare them against, so "
                    "nothing could be judged; this is 'could not look', never a "
                    "pass (f015bda876ac). Build the index and re-run."
                    % len(targeted)))
    failures = [
        "%s targets %s, already shipped" % (uid, (index.get(uid) or {}).get("target_release"))
        for uid in members
        if str((index.get(uid) or {}).get("target_release") or "") in shipped
    ]
    return _governance_outcome(
        "lock-target-release-current", failures, "target releases")


# ---------------------------------------------------------------------------
# F1 §4 (f01534a55e2b): the three columns the requirements table needs and the
# roster rows never carried — harm, result meaning, cure.
#
# WHY A PARALLEL DICT AND NOT THREE MORE TUPLE SLOTS. This file already keeps
# exactly one such table per roster (GOVERNANCE_VERIFIERS, BUILD_GUARD_VERIFIERS)
# and symmetry-checks it both ways at registration: a fact for a gate no roster
# names is the second list forming, and a roster row with no facts is a blank
# cell in the driver's table. Widening the tuples instead would have rewritten
# every unpack site of three rosters, including the publisher's, to carry data
# only the renderer reads. Same discipline, same two refusals, smaller blast.
#
# `description` is NOT reinterpreted as harm. The existing descriptions mix
# harm with the history that earned the row, which is why they are good prose
# and a bad column; `harm` is the one irreversible sentence, and the history
# stays where a reader of the code wants it.
# ---------------------------------------------------------------------------

GOVERNANCE_GATE_FACTS = {
    "lock-plan-record": {
        "harm": "A release is built, frozen and fired with no locked plan "
                "record, so stage and fire cannot resolve an activation and the "
                "public artifact has no governing decision behind it.",
        "result_meaning": "REFUSED: no plan record, or its status is not a plan "
                          "state — the lock cannot proceed (CLI exit 2; the "
                          "build exits 3 at Step 0.4). OPERATIONAL-ERROR: the "
                          "plan could not be READ, which is not a verdict about "
                          "it. SKIPPED: no --plan-uid was given, so nothing was "
                          "judged — not a pass.",
        "cure": "Create or lock the release-plan record and give the preflight "
                "its uid: `--plan-uid <uid>`; the plan's `status:` must be one "
                "of lib/release_capsule_contract.PLAN_STATUSES.",
    },
    "lock-ratchet-targets": {
        "harm": "The plan locks with no declared ratchet targets, so the build "
                "refuses late for a declaration that was knowable before any "
                "work started (v1.91 lost a build to exactly this).",
        "result_meaning": "REFUSED: ratchet_targets is undeclared or declared "
                          "empty. SKIPPED: no plan was supplied — the "
                          "declaration was never looked at.",
        "cure": "Declare `ratchet_targets:` on the release plan with the "
                "targets this release ratchets; an empty list is a declaration "
                "that nothing ratchets and must be deliberate.",
    },
    "lock-members-terminal": {
        "harm": "A plan locks over fan-in members that are still open, so the "
                "package asserts a completed run and every receipt binds to "
                "bytes containing work nobody closed.",
        "result_meaning": "REFUSED: at least one fan-in member is not `done`, "
                          "and every non-terminal member is named in the "
                          "detail. SKIPPED: the fan-in manifest or member "
                          "states were absent, so no member was judged.",
        "cure": "Settle each named member to its terminal done state (or remove "
                "it from the fan-in), then re-run this phase.",
    },
    "lock-criteria-readable": {
        "harm": "A dev-spec locks carrying acceptance criteria the lock gesture "
                "cannot see, so the release's Definition of Done is a claim no "
                "reader can check afterwards.",
        "result_meaning": "REFUSED: a fan-in dev-spec carries no "
                          "acceptance_criteria in FRONTMATTER (body criteria do "
                          "not count — that is the whole defect). SKIPPED: no "
                          "fan-in manifest or governed index was supplied.",
        "cure": "Move each named spec's acceptance criteria into frontmatter "
                "`acceptance_criteria:` and rebuild the index "
                "(vault/tools/tropo-rebuild-vault.py).",
    },
    "lock-verify-commands-runnable": {
        "harm": "A spec locks with a verify command naming a target that does "
                "not exist, so a criterion nobody can ever run is closed as "
                "verified and the plan's Definition of Done becomes a false "
                "claim at fire.",
        "result_meaning": "REFUSED: a verify command names a path or a "
                          "`python3 -m unittest` id that does not resolve in "
                          "this tree; each is named. PASS with detail: manual/peer-review "
                          "criteria and `<placeholder>` tokens were skipped by "
                          "declaration and are listed rather than silently "
                          "counted as checked.",
        "cure": "Fix the named command on the named criterion so its path or "
                "test id resolves in this tree, or declare the criterion "
                "`method: manual` or `method: peer-review` according to the "
                "capsule when it is genuinely a human procedure.",
    },
    "lock-target-release-current": {
        "harm": "A fan-in member targets a release that already shipped, so "
                "work is locked against a version that can never carry it and "
                "nothing reports the orphan (six specs sat that way, oldest 47 "
                "days).",
        "result_meaning": "REFUSED: a member's target_release is a version "
                          "already `status: shipped`, named with the member. "
                          "OPERATIONAL-ERROR: no governed index or no version "
                          "being cut, so the comparison could not be made.",
        "cure": "Retarget each named member to this release (or a future one) "
                "and rebuild the index, then re-run this phase.",
    },
}


GOVERNANCE_VERIFIERS = {
    "lock-plan-record": _lock_plan_record,
    "lock-ratchet-targets": _lock_ratchet_targets,
    "lock-members-terminal": _lock_members_terminal,
    "lock-criteria-readable": _lock_criteria_readable,
    "lock-verify-commands-runnable": _lock_verify_commands_runnable,
    "lock-target-release-current": _lock_target_release_current,
}


def _table_facts(facts: Dict[str, Any], roster_ids, roster_name: str, gate_id: str):
    """The harm/result-meaning/cure triple for one roster row, or refuse.

    F1 §4, in the same shape as the verifier symmetry checks above and for the
    same reason: a fact table that drifts from its roster is the second list the
    contract forbids. Checked BOTH ways — a fact for a gate no roster names is
    refused here, a roster row with no facts is refused at its first lookup.
    """
    stray = sorted(set(facts) - set(roster_ids))
    if stray:
        raise ReleaseGateError(
            "requirements-table fact(s) supplied for gate(s) not on %s: %s — add "
            "the row there; that roster is the only list" % (roster_name, ", ".join(stray))
        )
    row = facts.get(gate_id)
    if not row:
        raise ReleaseGateError(
            "no harm/result_meaning/cure declared for %s gate %r. Every "
            "registered gate is a row in the generated requirements table "
            "(F1 §4); a row with no cure sends the driver back to learning the "
            "rule by tripping the guard." % (roster_name, gate_id)
        )
    return row


def register_governance_gates(registry: GateRegistry) -> GateRegistry:
    """Bind the lock-static roster. Same one-list discipline as the fire roster."""
    roster_ids = [r[0] for r in LOCK_STATIC_GOVERNANCE_ROSTER]
    stray = sorted(set(GOVERNANCE_VERIFIERS) - set(roster_ids))
    if stray:
        raise ReleaseGateError(
            "verifier(s) for gate(s) not on LOCK_STATIC_GOVERNANCE_ROSTER: %s"
            % ", ".join(stray)
        )
    for gate_id, refusal_class, inputs, description in LOCK_STATIC_GOVERNANCE_ROSTER:
        verifier = GOVERNANCE_VERIFIERS.get(gate_id)
        if verifier is None:
            raise ReleaseGateError("no verifier for governance gate %r" % gate_id)
        facts = _table_facts(GOVERNANCE_GATE_FACTS, roster_ids,
                             "LOCK_STATIC_GOVERNANCE_ROSTER", gate_id)
        registry.register(
            Gate(
                gate_id=gate_id,
                refusal_class=refusal_class,
                required_inputs=tuple(inputs),
                verifier=verifier,
                description=description,
                harm=facts["harm"],
                result_meaning=facts["result_meaning"],
                cure=facts["cure"],
            )
        )
    return registry


#: F1 §4 facts for PRE_OUTWARD_FIRE_ROSTER. Every harm here is the same class —
#: the act after this boundary is public and cannot be recalled — so each row
#: says what specifically goes out wrong, not "the fire fails". The result
#: meaning always carries the same third sentence: these gates CANNOT be
#: certified from a scratch preflight, because the staged world they read does
#: not exist yet, and §4 requires them shown as later checks rather than passed.
PRE_OUTWARD_FIRE_GATE_FACTS = {
    "fire-staged-state": {
        "harm": "The fire publishes from a stale staged clone, so the bytes that "
                "go public are not the bytes the release verified.",
        "result_meaning": "REFUSED: the staged clone is absent or its HEAD is not "
                          "the staged sha (cmd_fire STALE-STAGE, exit 7). LATER "
                          "CHECK before staging: this gate has no staged world to "
                          "read, which is not a pass.",
        "cure": "Re-stage: `python3 vault/tools/tropo-publish-release.py stage "
                "--version <v>`, then re-run the publisher's preflight.",
    },
    "fire-remote-identity": {
        "harm": "A release is pushed to a remote that is not the pinned release "
                "remote — an irreversible publication to the wrong place.",
        "result_meaning": "REFUSED: the remote is not the pinned one, or the "
                          "staged clone's origin disagrees (cmd_fire exits 3/7). "
                          "LATER CHECK before staging.",
        "cure": "Repoint the staged clone's origin at the pinned release remote "
                "and re-stage; never edit the pin to match the clone.",
    },
    "fire-transport": {
        "harm": "The fire blocks on an interactive credential prompt mid-push "
                "(v1.90: 'Username for https://github.com', 120s, AFTER the "
                "confirm), leaving a half-published release.",
        "result_meaning": "REFUSED: `git ls-remote` could not reach the pinned "
                          "remote non-interactively. OPERATIONAL-ERROR: the probe "
                          "itself could not run. LATER CHECK before staging.",
        "cure": "Configure a non-interactive credential for the release remote "
                "(gh auth / credential helper) and re-probe before confirming.",
    },
    "fire-proof": {
        "harm": "A zip goes public whose checks were never run on these bytes, or "
                "were run on bytes that have since changed.",
        "result_meaning": "REFUSED: tropo-release-folder.py --verify refused the "
                          "folder (zip or packing list differs from the proof, or a "
                          "re-run check disagrees with it). LATER CHECK before the "
                          "folder is built.",
        "cure": "Rebuild the folder: python3 vault/tools/tropo-release-folder.py "
                "--plan <plan-uid>; never edit release-proof.json.",
    },
    "fire-package-asset": {
        "harm": "A release object is created with no zip attached, or one whose "
                "sealed briefing names another version — a published release "
                "customers cannot download or can download wrongly.",
        "result_meaning": "REFUSED: the zip is missing from dist/ or its sealed "
                          "briefing notes do not name this version (cmd_fire "
                          "exits 9/11). LATER CHECK before the package is frozen.",
        "cure": "Rebuild or restore the frozen zip at dist/ for this version and "
                "re-run the publisher's preflight.",
    },
    "fire-release-entry": {
        "harm": "The shipped flip and the update manifest have no type:release "
                "entry to write against, so customers' update path points at a "
                "release that does not exist in the vault.",
        "result_meaning": "REFUSED: no type:release entry for this version "
                          "(cmd_fire exit 11). LATER CHECK before staging.",
        "cure": "Create the release entry for this version and rebuild the index, "
                "then re-run the publisher's preflight.",
    },
    "fire-gh-auth": {
        "harm": "`gh release create` refuses mid-fire, after earlier outward steps "
                "have already happened, leaving a partially published release.",
        "result_meaning": "REFUSED: `gh auth status` is not green for the release "
                          "host (cmd_fire exit 10). LATER CHECK: this preflight "
                          "holds no provider credentials.",
        "cure": "`gh auth login` for the release host, then re-run the publisher's "
                "preflight.",
    },
    "fire-supabase-credentials": {
        "harm": "The zip and update-manifest upload refuses after the GitHub "
                "release is already public, so the announced release cannot be "
                "downloaded.",
        "result_meaning": "REFUSED: the Supabase URL/secret do not resolve from "
                          "env or tropo-app/.env.local (cmd_fire exit 11). LATER "
                          "CHECK: this preflight holds no provider credentials.",
        "cure": "Export the Supabase URL and service secret (or populate "
                "tropo-app/.env.local) and re-run the publisher's preflight.",
    },
    "fire-badge-target": {
        "harm": "The website badge push hangs on an interactive prompt after the "
                "release is already public.",
        "result_meaning": "REFUSED: the badge deploy remote did not answer a "
                          "read-only `git ls-remote` without prompting. LATER "
                          "CHECK before staging.",
        "cure": "Configure non-interactive credentials for the badge deploy "
                "remote, or disable the badge adapter for this fire deliberately.",
    },
}


def register_pre_outward_fire_gates(
    registry: GateRegistry, verifiers: Dict[str, Any]
) -> GateRegistry:
    """Bind the roster to the publisher's verifiers, one per row.

    A roster row with no verifier is registry misuse, not a skip: a gate that
    silently drops out of the phase is how a precondition reaches the human
    unchecked. A verifier for a gate the roster does not name is the second
    gate list forming, and is refused for the same reason.
    """
    roster_ids = {row[0] for row in PRE_OUTWARD_FIRE_ROSTER}
    stray = sorted(set(verifiers) - roster_ids)
    if stray:
        raise ReleaseGateError(
            "verifier(s) supplied for gate(s) not on PRE_OUTWARD_FIRE_ROSTER: %s "
            "— add the row here; this roster is the only list" % ", ".join(stray)
        )
    for gate_id, refusal_class, inputs, description in PRE_OUTWARD_FIRE_ROSTER:
        verifier = verifiers.get(gate_id)
        if verifier is None:
            raise ReleaseGateError(
                "no verifier supplied for pre-outward-fire gate %r" % gate_id
            )
        facts = _table_facts(PRE_OUTWARD_FIRE_GATE_FACTS, sorted(roster_ids),
                             "PRE_OUTWARD_FIRE_ROSTER", gate_id)
        registry.register(
            Gate(
                gate_id=gate_id,
                refusal_class=refusal_class,
                required_inputs=tuple(inputs),
                verifier=verifier,
                description=description,
                harm=facts["harm"],
                result_meaning=facts["result_meaning"],
                cure=facts["cure"],
            )
        )
    return registry


# ---------------------------------------------------------------------------
# v1.95 Spine B (f015997f8d8e): the BUILD's own guards, registered.
#
# tropo-build-release.py called its guards directly, in sequence, so the box
# failed at the first one each attempt — v1.94 took eight — and this preflight
# could not see them. Each row here wraps a pure check from lib/build_guards
# (one definition, two readers). A guard reading the assembled box declares
# ("extracted_tree",) and the registry computes it to candidate; a guard
# reading only the source tree declares ("source_tree",) and lands at
# lock-static. No row names its phase. First guard registered 2026-09-05 by
# argus-a171 as the shape proof; the census in AC1 follows in this roster.
# ---------------------------------------------------------------------------

BUILD_GUARD_ROSTER = (
    # ── candidate: readers of the assembled box ──
    ("build-score-formula-doctrine", "boot-read-missing-from-box",
     ("extracted_tree",),
     "the shipped .tropo-studio/score-formula-doctrine.md is present and carries "
     "real content — the shipped memory curator (50c0bdce) reads it at boot, and "
     "it was absent from every box for six releases while the build reported it "
     "copied, because step_7_create_vault_skeleton rmtree's the folder it had "
     "been copied into (ship-artifact f0155122c0b8, beat 4 of the first-day walk)"),
    ("build-mission-brief-slot", "confidentiality-leak-in-boot-slot",
     ("extracted_tree",),
     "the shipped .tropo-studio/mission-brief.md is present and is the generic "
     "<FILL: …> template — Argo's real crew brief once shipped verbatim as every "
     "customer studio's own mission, and that publication cannot be recalled "
     "(task 2ffda37e defect #1)"),
    ("build-shipped-surfaces", "box-missing-declared-surface",
     ("extracted_tree",),
     "the box carries 00-tropo-nav (non-empty) and the five workspace folders — "
     "both shipped silently missing in the v1.74 release walk (RT1/RT2, 1ee11d09); "
     "a box without its declared surfaces is a quiet hole every stranger opens"),
    ("build-no-stale-system-dir", "one-home-layout-regression",
     ("extracted_tree",),
     "system/ is absent and vault/updates/ present — ADR-045 One Home moved them "
     "together; a box on neither layout cannot apply its own updates"),
    ("build-no-studio-identity", "shipped-studio-identity",
     ("extracted_tree",),
     "no .tropo/studio-identity.md and no vault-entity record in the box — every "
     "customer who unzips a box carrying one begins life as the SAME Studio and "
     "their uids collide at the first federation; not recallable once downloaded "
     "(v1.95 Spine A AC1, Mike-ruled 2026-09-05)"),
    ("build-windows-path-budget", "path-too-long-for-windows",
     ("extracted_tree",),
     "every path in the box fits Windows' 260-unit limit (UTF-16 units, the "
     "terminating NUL included) under each declared destination in "
     "lib/windows_paths.py: Extract All into Downloads, the upgrade staging "
     "folder, and the applier's backup copy — earlier release zips held "
     "navigation paths Windows' own Extract All refused (task f015783af23a)"),
    ("build-shadow-substitutions", "shadow-pair-unfulfilled",
     ("source_tree", "extracted_tree"),
     "every SHADOW designation substituted: twin in the box, source out — a "
     "withheld source with no twin is a hole where a document was promised"),
    ("build-release-harness", "box-fails-own-regression",
     ("source_tree", "extracted_tree"),
     "the box passes .tropo/scripts/test-harness-check.py — a release that fails "
     "its own mechanical regression froze a package digest every receipt then "
     "attested (Step 10.5, brief f13cc214)"),
    ("build-box-self-test", "box-self-test-red",
     ("extracted_tree",),
     "the shipped tropo-test.py --quick runs GREEN or YELLOW inside the box; RED "
     "refuses — a box whose own test surface fails inside itself was frozen and "
     "green-lit (v1.80 S2, be1979b6)"),
    ("build-box-post-upgrade-diagnostic", "box-post-upgrade-diagnostic-fail",
     ("extracted_tree",),
     "the shipped tropo-post-upgrade-diagnostic.py reads PASS on an initialized copy of "
     "the box with the fixture actor; FAIL refuses, UNAVAILABLE could not run — the one "
     "command the update walk's Step 9 names must work in the box it ships in "
     "(dev-spec f0152d36c336 AC8)"),
    ("build-box-registry-rows", "box-registry-empty",
     ("extracted_tree",),
     "subsystem-registry.jsonl in the box carries rows — an empty registry means "
     "regeneration never landed and the box is incomplete (v1.80 S2)"),
    # ── candidate: Spine A's reachability rows (f015de6b3a18 AC7), declared there,
    # registered here; none can pass on an empty box ──
    ("build-doc-currency", "dead-shipped-instruction",
     ("source_tree", "extracted_tree"),
     "every path a shipped instruction document names resolves inside the box — "
     "a reader following a dead link in a playbook is stranded in a box that "
     "certified itself complete (Spine A AC7 row a)"),
    ("build-no-shell-instructions", "shell-command-as-instruction",
     ("extracted_tree",),
     "no shipped concierge instruction is a bare shell command presented as prose "
     "— Po renders a clickable link, else an absolute path, never `open <path>` "
     "(Mike-ruled 2026-09-05; Spine A AC7 row b)"),
    ("build-changelog-names-version", "changelog-drift",
     ("extracted_tree", "version_string"),
     "the shipped CHANGELOG.md carries a `## [version]` entry for the version being "
     "shipped — a plain header promise drifted twice before the G83 gate (AC7 row c)"),
    ("build-memory-surfaces", "memory-sovereignty-surface-missing",
     ("extracted_tree",),
     "every boot-routed memory-sovereignty surface tropo-memory.capsule names ships "
     "and carries the rule (OP-14 in the principles; CLAUDE.md §Memory Writes) — "
     "an agent this box creates must never learn to pin memory in a harness store "
     "(Spine A AC6/AC7 row i)"),
    # ── lock-static: readers of the source tree only — these now speak BEFORE a
    # build is attempted, which is the whole compiler-loop point ──
    ("build-covenant-floor", "update-covenant-violation",
     ("source_tree",),
     "THE FLOOR TEST (ADR-049 layer 2, fc4874f4): the gauntlet catches a planted "
     "violation and the real run shows zero user-file churn — an update built "
     "from this tree would otherwise overwrite files a customer authored"),
    ("build-overwrite-guard", "deletion-of-governed-substrate",
     ("version_string",),
     "no existing build/testing dir for this version disagrees with it or lacks a "
     "version.md stamp — the V36 2026-04-30 scenario handed prior working content "
     "to an unconditional rmtree; --force is the deliberate case, via context"),
    ("build-no-absolute-paths", "machine-path-leak",
     ("source_tree",),
     "no file in the shipped tool corpus (vault/tools, .tropo/scripts) outside the "
     "allowlist carries an absolute machine path — "
     "v1.90 came one paste from public with three maintainer scripts hard-coded "
     "to one machine while the box's test-report certified their absence"),
    ("build-activation-key", "unreconstructable-identity-or-lineage",
     ("pipeline_run", "version_string"),
     "the Pipeline Activation Key minted at produce-release-folder verifies for "
     "this activation (or the attested-build fallback for this version) — a box "
     "built standalone is believed to have passed gates that never ran"),
)


def _tree(context: Dict[str, Any], key: str) -> str:
    """A path input the verifier is about to judge. Talos T62 measured
    (2026-09-05, evt_32a4374c291f9a09_00000005): run_phase treats an EMPTY
    string as present, so Path('') is the current directory and five box gates
    PASSED while judging the live Studio. The registry's absence rule is by
    phase, not by type (a settled Gate contract), so the cure lives here, in
    the verifiers that read paths: a blank path is an operational error that
    names itself, never a tree to judge."""
    value = context.get(key)
    if value is None or not str(value).strip():
        raise _BlankTreeInput("%s is blank in the context — the gate would judge the "
                              "current directory, not the box" % key)
    return str(value)


class _BlankTreeInput(RuntimeError):
    pass


def _problems_outcome(gate_id: str, problems, detail_ok: str, evidence=None) -> GateOutcome:
    """One shape for every build guard: name every problem, never only the first."""
    if problems:
        return GateOutcome(
            gate_id=gate_id, verdict=VERDICT_REFUSED,
            detail="; ".join(problems),
            evidence={"problems": list(problems), "count": len(problems), **(evidence or {})},
        )
    return GateOutcome(gate_id=gate_id, verdict=VERDICT_PASS, detail=detail_ok,
                       evidence=dict(evidence or {}))


def _build_shipped_surfaces(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome(
        "build-shipped-surfaces",
        build_guards.shipped_surfaces_problems(_tree(context, "extracted_tree")),
        "00-tropo-nav + %d workspace folders present" % (len(build_guards.SHIPPED_SURFACES) - 1))


def _build_no_stale_system_dir(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome(
        "build-no-stale-system-dir",
        build_guards.stale_system_dir_problems(_tree(context, "extracted_tree")),
        "system/ absent; vault/updates/ present")


def _build_no_studio_identity(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome(
        "build-no-studio-identity",
        build_guards.studio_identity_problems(_tree(context, "extracted_tree")),
        "no studio-identity manifest and no vault-entity record in the box")


def _build_windows_path_budget(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome(
        "build-windows-path-budget",
        build_guards.windows_path_problems(_tree(context, "extracted_tree")),
        "every box path fits the declared Windows destinations")


def _build_shadow_substitutions(context: Dict[str, Any]) -> GateOutcome:
    from lib import ship_verdict
    resolver = ship_verdict.build_resolver(_tree(context, "source_tree"))
    pairs = resolver.shadow_pairs()
    if not pairs:
        return GateOutcome(gate_id="build-shadow-substitutions", verdict=VERDICT_PASS,
                           detail="no SHADOW designations in this manifest")
    problems, confirmed = build_guards.shadow_substitution_problems(
        _tree(context, "extracted_tree"), pairs)
    return _problems_outcome(
        "build-shadow-substitutions", problems,
        "%d SHADOW pair(s) substituted" % len(confirmed), {"confirmed": confirmed})


def _build_release_harness(context: Dict[str, Any]) -> GateOutcome:
    problems, out = build_guards.release_harness_problems(
        _tree(context, "source_tree"), _tree(context, "extracted_tree"))
    return _problems_outcome("build-release-harness", problems,
                             "test-harness regression PASS", {"output": out[-2000:]})


def _build_box_self_test(context: Dict[str, Any]) -> GateOutcome:
    # ON AN INITIALIZED DISPOSABLE COPY, not the shipped bytes (f0152b4c4ef4,
    # argus-a175's direction). A box ships without its index by design, so the
    # shipped bytes can only answer NOT INITIALIZED — this gate spent its whole
    # life asking the artifact a question it could not answer, and refusing it
    # for the answer. The copy is initialized the way the BUILD does it
    # (--no-genesis), the artifact is never touched, and the copy is discarded.
    problems, out = build_guards.box_self_test_on_initialized_copy(
        _tree(context, "extracted_tree"))
    return _problems_outcome("build-box-self-test", problems,
                             "shipped self-test GREEN/YELLOW on an initialized copy; "
                             "artifact untouched", {"output": out[-2000:]})


def _build_box_post_upgrade_diagnostic(context: Dict[str, Any]) -> GateOutcome:
    # dev-spec f0152d36c336 AC8. On an initialized disposable copy WITH genesis and the
    # fixture actor (the diagnostic mints a list, which needs a studio identity); the copy's
    # own diagnostic copies it again. FAIL refuses; UNAVAILABLE could not run, which is this
    # registry's operational error (blocking here, a stop in the release folder); no new
    # override or severity. The evidence carries the diagnostic's verdict line. A box whose own
    # update walk does not name the diagnostic (a release that predates it) reads NOT APPLICABLE:
    # a pass that says so and says why, because the build phase stops on anything that is not a
    # pass and there is nothing in such a box to prove; the premise was read, never assumed.
    outcome, problems, evidence = build_guards.post_upgrade_diagnostic_on_initialized_copy(
        _tree(context, "extracted_tree"))
    if outcome == build_guards.DIAGNOSTIC_COULD_NOT_RUN:
        return GateOutcome(gate_id="build-box-post-upgrade-diagnostic", verdict=VERDICT_ERROR,
                           detail="could-not-run: " + "; ".join(problems), evidence=evidence)
    if outcome == build_guards.DIAGNOSTIC_NOT_APPLICABLE:
        return GateOutcome(gate_id="build-box-post-upgrade-diagnostic", verdict=VERDICT_PASS,
                           detail="not applicable: " + evidence["not_applicable_reason"], evidence=evidence)
    return _problems_outcome("build-box-post-upgrade-diagnostic", problems,
                             "%s on an initialized copy of the box (a copy of a copy); "
                             "artifact untouched" % evidence.get("verdict_line"), evidence)


def _build_box_registry_rows(context: Dict[str, Any]) -> GateOutcome:
    problems, note = build_guards.box_registry_rows_problems(_tree(context, "extracted_tree"))
    return _problems_outcome("build-box-registry-rows", problems, note)


def _build_covenant_floor(context: Dict[str, Any]) -> GateOutcome:
    problems, out = build_guards.covenant_floor_problems(_tree(context, "source_tree"))
    return _problems_outcome("build-covenant-floor", problems,
                             "gauntlet caught the planted violation; real run shows zero churn",
                             {"output": out[-2000:]})


def _build_score_formula_doctrine(context: Dict[str, Any]) -> GateOutcome:
    problems, _body = build_guards.score_formula_doctrine_problems(
        _tree(context, "extracted_tree"))
    if problems:
        return GateOutcome(
            gate_id="build-score-formula-doctrine",
            verdict=VERDICT_REFUSED,
            detail="score-formula doctrine: %s" % "; ".join(problems),
            evidence={"problems": list(problems), "count": len(problems)},
        )
    return GateOutcome(
        gate_id="build-score-formula-doctrine", verdict=VERDICT_PASS,
        detail="%s ships and carries real content"
               % build_guards.SCORE_FORMULA_DOCTRINE_REL,
    )


def _build_mission_brief_slot(context: Dict[str, Any]) -> GateOutcome:
    problems = build_guards.mission_brief_slot_problems(_tree(context, "extracted_tree"))
    if problems:
        return GateOutcome(
            gate_id="build-mission-brief-slot",
            verdict=VERDICT_REFUSED,
            detail="mission-brief slot: %s" % "; ".join(problems),
            evidence={"problems": list(problems), "count": len(problems)},
        )
    return GateOutcome(
        gate_id="build-mission-brief-slot", verdict=VERDICT_PASS,
        detail="%s is the generic <FILL: …> template" % build_guards.MISSION_BRIEF_SLOT_REL,
    )


def _build_overwrite_guard(context: Dict[str, Any]) -> GateOutcome:
    releases_root = context.get("releases_root")
    if not releases_root:
        return GateOutcome(gate_id="build-overwrite-guard", verdict=VERDICT_ERROR,
                           detail="releases_root is not in the context; the roots seam could not be read")
    return _problems_outcome(
        "build-overwrite-guard",
        build_guards.overwrite_problems(context["version_string"], releases_root,
                                        force=bool(context.get("force"))),
        "no conflicting build/testing dir for v%s under %s" % (context["version_string"], releases_root))


def _build_no_absolute_paths(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome(
        "build-no-absolute-paths",
        build_guards.absolute_path_problems(_tree(context, "source_tree")),
        "no absolute machine paths in committed files outside the allowlist")


def _build_activation_key(context: Dict[str, Any]) -> GateOutcome:
    problems, detail = build_guards.activation_key_problems(
        context.get("metadata_root") or _tree(context, "source_tree"),
        context["pipeline_run"], context["version_string"])
    return _problems_outcome("build-activation-key", problems, detail)


def _build_doc_currency(context: Dict[str, Any]) -> GateOutcome:
    # `governed_uids` arrives from a commit-backed row provider when the caller has one
    # (task f015063bf33c); absent, the guard resolves the set from the source tree's index.
    supplied = context.get("governed_uids")
    # THE COUNT IS IN THE DETAIL BY RULING (Argus A183, AC11 condition d): a reader must be
    # able to tell "nothing was wrong" from "nothing was examined". A uid arm that
    # classified against 4,223 governed uids and one that classified against zero both
    # print a bare pass otherwise, and the second one is the blindness this whole task
    # exists to end — the same distinction the old forward-target guard destroyed when it
    # reported "0 pairs checked — all present".
    if supplied is None:
        source = "resolved from the source tree's index"
    else:
        source = "%d governed uid(s) supplied by the caller" % len(supplied)
    return _problems_outcome("build-doc-currency",
                             build_guards.doc_currency_problems(
                                 _tree(context, "source_tree"), _tree(context, "extracted_tree"),
                                 known_uids=supplied),
                             "every shipped instruction reference resolves inside the box "
                             "(%s)" % source)


def _build_no_shell_instructions(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome("build-no-shell-instructions",
                             build_guards.shell_instruction_problems(_tree(context, "extracted_tree")),
                             "no shipped concierge instruction is a shell command presented as prose")


def _build_changelog_names_version(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome("build-changelog-names-version",
                             build_guards.changelog_names_version_problems(_tree(context, "extracted_tree"), context["version_string"]),
                             "CHANGELOG.md names v%s" % context["version_string"])


def _build_memory_surfaces(context: Dict[str, Any]) -> GateOutcome:
    return _problems_outcome("build-memory-surfaces",
                             build_guards.memory_surfaces_problems(_tree(context, "extracted_tree")),
                             "both memory-sovereignty surfaces ship and carry the rule")


#: F1 §4 facts for BUILD_GUARD_ROSTER. The result meanings are NOT uniform
#: prose: the two build steps that run these phases disagree today on what a
#: SKIPPED row means (step_0_4_lock_static_gates treats it as ok at :3461,
#: step_10_9_candidate_gates treats it as not-ok at :3525), and §4 settles it —
#: "Missing inputs produce named untested rows and a non-green preflight, not
#: skipped-green". So every row below says what SKIPPED means for the driver,
#: because "skipped" is the word a reader mistakes for "fine".
BUILD_GUARD_FACTS = {
    "build-score-formula-doctrine": {
        "harm": "The shipped memory curator reads a doctrine file that is not in "
                "the box, so every Studio built from this release scores memory "
                "against nothing and the build reports the file copied.",
        "result_meaning": "REFUSED: the doctrine file is absent or empty in the "
                          "box; the seal is refused (build exit 12). SKIPPED: no "
                          "box was handed to this gate — the file was never "
                          "looked for, which is not a pass.",
        "cure": "Run step_7_2_seed_score_formula_doctrine AFTER "
                "step_7_create_vault_skeleton (it rmtree's .tropo-studio/), then "
                "rebuild the box.",
    },
    "build-mission-brief-slot": {
        "harm": "Argo's real crew brief ships verbatim as every customer "
                "Studio's own mission. A publication of someone else's "
                "confidential brief cannot be recalled.",
        "result_meaning": "REFUSED: the shipped mission-brief is absent or is not "
                          "the generic <FILL: …> template; the seal is refused. "
                          "SKIPPED: no box — the slot was never read.",
        "cure": "Re-seed the slot from vault/templates/root-docs/"
                "mission-brief.template.md (step_7_1_seed_mission_brief_slot) and "
                "rebuild; never hand-edit the box.",
    },
    "build-shipped-surfaces": {
        "harm": "A box ships missing 00-tropo-nav or a declared workspace "
                "folder — a quiet hole every stranger opens on their first day, "
                "in bytes already downloaded.",
        "result_meaning": "REFUSED: every missing surface AND an empty nav are "
                          "named together, never one at a time. SKIPPED: no box "
                          "was supplied.",
        "cure": "Rebuild: step_9b_regenerate_tropo_nav and the skeleton step own "
                "these surfaces. A hand-created empty folder satisfies the check "
                "and not the customer.",
    },
    "build-no-stale-system-dir": {
        "harm": "A box ships on neither the pre- nor post-ADR-045 layout, so it "
                "cannot apply its own updates and every customer on it is "
                "stranded at the version they installed.",
        "result_meaning": "REFUSED: system/ is present or vault/updates/ is "
                          "absent. SKIPPED: no box was supplied.",
        "cure": "Rebuild from a tree on the One Home layout; do not delete "
                "system/ from the box by hand, because the source that produced "
                "it is what ships next time.",
    },
    "build-no-studio-identity": {
        "harm": "Every customer who unzips the box begins life as the SAME "
                "Studio, and their uids collide at the first federation. Not "
                "recallable once downloaded.",
        "result_meaning": "REFUSED: a .tropo/studio-identity.md or a vault-entity "
                          "row is in the box; both are named. SKIPPED: no box was "
                          "supplied, so identity leakage was never checked.",
        "cure": "Run step_10_sanitize_argo_identity and rebuild; a box is "
                "identity-free by construction, so a manual delete hides the "
                "builder defect rather than fixing it.",
    },
    "build-windows-path-budget": {
        "harm": "A Windows user cannot open or extract the release zip with the "
                "built-in tool (\"The Compressed (zipped) Folder is invalid\"), "
                "or an upgrade cannot unzip its image, in bytes already "
                "downloaded.",
        "result_meaning": "REFUSED: every path over the limit is named with its "
                          "length in UTF-16 units and the destination it fails "
                          "under. SKIPPED: no box was supplied.",
        "cure": "Navigation paths are sized by tropo-rehydrate.py: rebuild the "
                "box from tools that carry the budget. Any other named path is "
                "shortened at its source, then the box is rebuilt.",
    },
    "build-shadow-substitutions": {
        "harm": "A SHADOW-designated source is withheld with no twin shipped in "
                "its place, so the box has a hole where a document was promised.",
        "result_meaning": "REFUSED: a designated pair is unfulfilled, named by "
                          "pair. PASS with 'no SHADOW designations' means the "
                          "manifest declares none — a real pass, not a skip. "
                          "SKIPPED: source tree or box absent.",
        "cure": "Author the twin for each named SHADOW designation, or withdraw "
                "the designation in the ship-artifact manifest, then rebuild.",
    },
    "build-release-harness": {
        "harm": "A box that fails its own mechanical regression is frozen and "
                "every downstream receipt attests that digest, so the evidence "
                "set certifies a package known to be broken.",
        "result_meaning": "REFUSED: .tropo/scripts/test-harness-check.py failed "
                          "inside the box; the tail of its output is the "
                          "evidence. OPERATIONAL-ERROR: the harness could not "
                          "run at all. SKIPPED: source tree or box absent.",
        "cure": "Run the harness against the box, fix the named failure IN THE "
                "SOURCE TREE, and rebuild — patching the box leaves the defect "
                "in the next release.",
    },
    "build-box-self-test": {
        "harm": "A box whose own shipped test surface fails inside itself is "
                "frozen and green-lit, so the first thing a customer runs is the "
                "thing that was already red.",
        "result_meaning": "REFUSED: the shipped tropo-test.py --quick ran RED on "
                          "an initialized disposable copy (the artifact itself is "
                          "never touched). SKIPPED: no box was supplied.",
        "cure": "Read the RED test names in the evidence tail, fix them in the "
                "source tree, rebuild. A box ships without its index by design, "
                "so 'NOT INITIALIZED' is a fixture defect, not a product one.",
    },
    "build-box-post-upgrade-diagnostic": {
        "harm": "The update walk's Step 9 tells every upgraded Studio to run "
                "tropo-post-upgrade-diagnostic.py; a box whose own diagnostic "
                "fails, or cannot run, ships a Step 9 that sends every customer to "
                "the manual battery or to a false verdict.",
        "result_meaning": "REFUSED: the box's diagnostic read FAIL on an initialized "
                          "disposable copy with the fixture actor (the failing "
                          "primitives are named), the box lacks the tool, or the box "
                          "changed while the gate ran. OPERATIONAL-ERROR: could not "
                          "run, the diagnostic read UNAVAILABLE or wrote no receipt "
                          "(a release carrying it is unshippable). SKIPPED: no box "
                          "was supplied.",
        "cure": "Read the named primitive and its detail in the evidence (the "
                "verdict line and vector are there), fix it in the source tree and "
                "rebuild. For UNAVAILABLE, the reason code names what was missing "
                "(an instrument, the actor, a timeout).",
    },
    "build-box-registry-rows": {
        "harm": "The box ships an empty subsystem registry, so regeneration "
                "never landed and the release is incomplete in a way the "
                "manifest still calls complete.",
        "result_meaning": "REFUSED: subsystem-registry.jsonl in the box carries "
                          "no rows. SKIPPED: no box was supplied.",
        "cure": "Re-run the registry regeneration step in the source tree and "
                "rebuild the box.",
    },
    "build-doc-currency": {
        "harm": "A reader following a link in a shipped playbook is stranded "
                "inside a box that certified itself complete.",
        "result_meaning": "REFUSED: every shipped instruction reference that does "
                          "not resolve inside the box is named with its file. "
                          "SKIPPED: source tree or box absent.",
        "cure": "Fix each named reference in the source document (or ship the "
                "file it names) and rebuild; the box is not the place to edit.",
    },
    "build-no-shell-instructions": {
        "harm": "A shipped concierge instruction is a bare shell command "
                "presented as prose, so a first-day reader is told to paste "
                "something instead of clicking what the product renders.",
        "result_meaning": "REFUSED: each offending shipped instruction is named. "
                          "SKIPPED: no box was supplied.",
        "cure": "Rewrite the named instruction to render a clickable link, else "
                "an absolute path — never `open <path>` — and rebuild.",
    },
    "build-changelog-names-version": {
        "harm": "The shipped CHANGELOG has no entry for the version in the box, "
                "so the artifact a customer downloads cannot say what changed in "
                "it.",
        "result_meaning": "REFUSED: no `## [<version>]` entry in the box's "
                          "CHANGELOG.md for the version being cut. SKIPPED: no "
                          "box, or no version string reached the context — the "
                          "v1.95 candidate #1 case, where '' was compared "
                          "against `## []`.",
        "cure": "Promote [Unreleased] -> [<version>] in the SOURCE CHANGELOG.md "
                "before the build, then rebuild; a post-freeze promotion voids "
                "every instrument receipt.",
    },
    "build-memory-surfaces": {
        "harm": "An agent created by this box learns to pin memory in a "
                "harness-private store, so its work does not survive the harness "
                "and OP-14's portability promise is false on the shipped bytes.",
        "result_meaning": "REFUSED: a boot-routed memory-sovereignty surface is "
                          "missing from the box or does not carry the rule; each "
                          "is named. SKIPPED: no box was supplied.",
        "cure": "Restore the named surface in the source tree with the memory "
                "rule intact (tropo-memory.capsule declares the set) and rebuild.",
    },
    "build-covenant-floor": {
        "harm": "An update built from this tree overwrites files a customer "
                "authored. Their work is gone and no version of it exists "
                "anywhere.",
        "result_meaning": "REFUSED: the gauntlet did not catch its planted "
                          "violation, or the real run showed user-file churn; the "
                          "output tail is the evidence. OPERATIONAL-ERROR: the "
                          "floor test could not run. SKIPPED: no source tree.",
        "cure": "Read the gauntlet output, fix the update classifier that let the "
                "planted violation through, and re-run the floor test before "
                "building.",
    },
    "build-overwrite-guard": {
        "harm": "An unconditional rmtree hands prior working content in the "
                "release output directory to deletion — the V36 2026-04-30 "
                "scenario, content outside git.",
        "result_meaning": "REFUSED: a build/testing directory for this version "
                          "exists and disagrees with it or carries no version.md "
                          "stamp. PASS under --force: the deliberate overwrite, "
                          "recorded. OPERATIONAL-ERROR: the roots seam did not "
                          "supply releases_root.",
        "cure": "Move or delete the named stale directory yourself after reading "
                "it, or pass --force deliberately when the overwrite is what you "
                "intend.",
    },
    "build-no-absolute-paths": {
        "harm": "Shipped tools carry one maintainer's machine paths into every "
                "customer's Studio (v1.90 came one paste from public with three), "
                "while the box's own test-report certified their absence.",
        "result_meaning": "REFUSED: every offending file:line outside the "
                          "allowlist is named in one report. SKIPPED: no source "
                          "tree was supplied.",
        "cure": "Replace each named absolute path with a resolved root "
                "(lib/tropo_roots.py), or add the file to the declared allowlist "
                "if it is genuinely maintainer-only.",
    },
    "build-activation-key": {
        "harm": "A box built standalone is believed to have passed pipeline "
                "gates that never ran, so its lineage cannot be reconstructed "
                "and its receipts attest a process that did not happen.",
        "result_meaning": "REFUSED: no valid Pipeline Activation Key for this "
                          "activation and no attested-build fallback for this "
                          "version. SKIPPED: no --activation-uid was given, so "
                          "nothing was verified — the build treats that as a "
                          "REFUSAL (it passes '' rather than None), and this "
                          "preflight reports it as a named untested row.",
        "cure": "Drive the release through the pipeline runtime so the key is "
                "minted at produce-release-folder, then pass "
                "--activation-uid <uid>.",
    },
}


BUILD_GUARD_VERIFIERS = {
    "build-score-formula-doctrine": _build_score_formula_doctrine,
    "build-mission-brief-slot": _build_mission_brief_slot,
    "build-doc-currency": _build_doc_currency,
    "build-no-shell-instructions": _build_no_shell_instructions,
    "build-changelog-names-version": _build_changelog_names_version,
    "build-memory-surfaces": _build_memory_surfaces,
    "build-overwrite-guard": _build_overwrite_guard,
    "build-no-absolute-paths": _build_no_absolute_paths,
    "build-activation-key": _build_activation_key,
    "build-shipped-surfaces": _build_shipped_surfaces,
    "build-no-stale-system-dir": _build_no_stale_system_dir,
    "build-no-studio-identity": _build_no_studio_identity,
    "build-windows-path-budget": _build_windows_path_budget,
    "build-shadow-substitutions": _build_shadow_substitutions,
    "build-release-harness": _build_release_harness,
    "build-box-self-test": _build_box_self_test,
    "build-box-post-upgrade-diagnostic": _build_box_post_upgrade_diagnostic,
    "build-box-registry-rows": _build_box_registry_rows,
    "build-covenant-floor": _build_covenant_floor,
}


def register_build_gates(registry: GateRegistry) -> GateRegistry:
    """Bind the build-guard roster. Same one-list discipline as the other two."""
    roster_ids = [r[0] for r in BUILD_GUARD_ROSTER]
    stray = sorted(set(BUILD_GUARD_VERIFIERS) - set(roster_ids))
    if stray:
        raise ReleaseGateError(
            "verifier(s) for gate(s) not on BUILD_GUARD_ROSTER: %s" % ", ".join(stray)
        )
    for gate_id, refusal_class, inputs, description in BUILD_GUARD_ROSTER:
        verifier = BUILD_GUARD_VERIFIERS.get(gate_id)
        if verifier is None:
            raise ReleaseGateError("no verifier for build guard %r" % gate_id)
        facts = _table_facts(BUILD_GUARD_FACTS, roster_ids,
                             "BUILD_GUARD_ROSTER", gate_id)
        registry.register(
            Gate(
                gate_id=gate_id,
                refusal_class=refusal_class,
                required_inputs=tuple(inputs),
                verifier=verifier,
                description=description,
                harm=facts["harm"],
                result_meaning=facts["result_meaning"],
                cure=facts["cure"],
            )
        )
    return registry


def build_registry(fire_verifiers: Optional[Dict[str, Any]] = None) -> GateRegistry:
    registry = GateRegistry()
    # Stream 1 AC1: the governance preconditions, at the boundary the registry
    # computes for them — which is lock-static, because their inputs are all
    # planning facts. v1.91 met these one at a time from inside the build.
    register_governance_gates(registry)
    # v1.95 Spine B: the build's guards, at the boundary the registry computes
    # for each (candidate for box readers, lock-static for tree readers).
    register_build_gates(registry)
    # The fourth Gate construction site in this file, and the one the F1 plan's
    # own enumeration missed: it is inline here rather than on a roster, so a
    # sweep that edits the three register_* functions leaves it behind. It
    # carries its requirements-table facts inline for the same reason.
    registry.register(
        Gate(
            gate_id="ship-python-floor",
            refusal_class="ship-interpreter-floor",
            required_inputs=("source_tree", "shipped_tool_corpus"),
            verifier=_ship_python_floor,
            description=(
                "PEP-604 annotations in shipped tools without postponed "
                "annotations or a declared 3.10+ floor"
            ),
            harm=(
                "Shipped tools crash on the oldest interpreter a Studio "
                "presents, so a customer on Python 3.9 unzips a box whose "
                "tools cannot start — discovered by them, after download."
            ),
            result_meaning=(
                "REFUSED: at least one shipped tool would not run on Python "
                "3.9; the count and the first 20 findings are the evidence. "
                "OPERATIONAL-ERROR: the validator could not be loaded, which "
                "is not a verdict about the corpus. SKIPPED: no source tree or "
                "no shipped tool corpus was supplied, so nothing was scanned."
            ),
            cure=(
                "Add `from __future__ import annotations` to each named tool, "
                "or rewrite the PEP-604 annotation, or raise the declared "
                "interpreter floor deliberately."
            ),
        )
    )
    # S3 AC1 (176a8995): the pre-outward-fire roster, when the publisher
    # hands in the verifiers that can read its staged world.
    if fire_verifiers is not None:
        register_pre_outward_fire_gates(registry, fire_verifiers)
    return registry


# --------------------------------------------------------------------------- #
# F1 §4 — ONE requirements view, rendered from code                            #
# --------------------------------------------------------------------------- #

#: F1 §4: "F6 is shown as separately unbuilt, not a phantom passing guard."
#: The contract's Scope Boundaries exclude F6's prose-claims scanner, and the
#: honest rendering of an excluded check is a named row saying so. Absent, it
#: reads as covered by something; passed, it is a lie.
UNBUILT_CHECKS = (
    {
        "id": "prose-claims-scanner",
        "owner": "F6 (out of scope for F1, contract Scope Boundaries)",
        "harm": "Two v1.94 candidates were sealed and retired for "
                "stranger-facing claims no guard reads at all (task "
                "f015239b1d33). Nothing in this table catches that class.",
        "cure": "Read the stranger-facing prose yourself before the seal; F1 "
                "does not check it and must not be read as though it does.",
    },
)

#: Verdict words the table uses for rows that are NOT gate outcomes, kept
#: distinct from release_gates.VERDICT_* so a reader can never mistake a row
#: about coverage for a row about a result.
ROW_REGISTERED = "REGISTERED"
ROW_LATER_CHECK = "LATER CHECK"
ROW_UNBUILT = "SEPARATELY UNBUILT"


def _wrap(label: str, text: str, width: int = 96) -> List[str]:
    """One labelled field, wrapped, as table lines. Never truncated: a cure cut
    off at the column width is a cure the driver cannot perform."""
    import textwrap
    body = " ".join(str(text or "").split())
    if not body:
        body = "(none declared)"
    lines = textwrap.wrap(body, width=width) or [body]
    out = ["      %-16s %s" % (label + ":", lines[0])]
    out.extend("      %-16s %s" % ("", line) for line in lines[1:])
    return out


def render_requirements_table(registry: GateRegistry, *, selection=None) -> List[str]:
    """The release machinery's requirements, as one readable view, from code.

    F1 §4: "Derive a readable requirements table from each registered guard:
    stable ID, phase, required inputs, harm, verifier, result/exit meaning and
    cure. Render the table from code for the driver; do not maintain a second
    handwritten guard list." The older task this folds in (f0158b5e17e0) states
    the same rule as an asymmetry test: "A guard in the code that is not in the
    document is a defect; a row in the document with no guard is a defect." The
    only way to make that unfalsifiable is to have no document — so the table is
    the registry, read out loud.

    Three kinds of row, each named rather than absent:

    * REGISTERED — a gate in this registry, with the phase the registry
      COMPUTED for it (never the phase it asked for).
    * LATER CHECK — a roster row that cannot register in this mode. The
      pre-outward-fire roster registers only when the publisher hands in the
      verifiers that read its staged world, so from a scratch preflight these
      gates have nothing to read. §4: "The preflight cannot certify
      unavailable remote fire facts before staging; show those rows as later
      checks, never as passed." Omitting them entirely is the other failure —
      a driver counts the rows and believes that is the whole set.
    * SEPARATELY UNBUILT — F6's prose-claims scanner (:data:`UNBUILT_CHECKS`).

    `selection` (an evaluated `release_verify.ClaimSelection`) appends the
    INSTRUMENT half through `release_verify.requirement_lines`, so the guard
    half and the instrument half are one view rather than two documents a
    driver has to reconcile. Without it the table says so, rather than implying
    the guards are everything this release owes.
    """
    lines: List[str] = []
    lines.append("=" * 100)
    lines.append("RELEASE REQUIREMENTS — a REFERENCE CATALOGUE, not a result")
    lines.append("=" * 100)
    #: IT MUST SAY WHAT IT IS BEFORE IT SAYS ANYTHING ELSE (task f015f14e32e7,
    #: Mike's rule 4, 2026-09-12). A Haiku reader given 400 lines of gates,
    #: harms and cures answered "I CANNOT TELL" to whether it had succeeded —
    #: the only one of the three F1 surfaces to fail that question outright.
    #: Nothing here is a verdict: no gate has run, nothing has passed, nothing
    #: has failed. Read cold, a long table of checks looks exactly like a
    #: report ABOUT checks, and the rule is explicit that the cure is to name
    #: itself as reference material rather than to manufacture a pass so a cold
    #: read answers yes.
    lines.append("")
    lines.append("NO CHECKS HAVE RUN. This is the list of what the release "
                 "machinery WOULD check, generated from the live gate registry "
                 "so it cannot drift from the code. Nothing below has passed or "
                 "failed, and no verdict about any release exists on this page.")
    lines.append("")
    lines.append("To get real results, run the gates against a boundary:")
    lines.append("    python3 vault/tools/tropo-release-preflight.py --phase all "
                 "--vault . --plan-uid <the release plan> "
                 "--activation-uid <the release activation>")
    lines.append("  Without --plan-uid only the gates needing no plan can fire; "
                 "the rest report skipped-inputs-absent, which is not a pass "
                 "either.")
    lines.append("")
    lines.append("(Generated from the registry per dev-spec f01534a55e2b §4 — "
                 "there is deliberately no second, handwritten list.)")

    gates = registry.all_gates()
    registered_ids = {gate.gate_id for gate in gates}
    #: Hoisted: the roster's own id list, which _table_facts checks the fact
    #: table against both ways. Derived once here rather than per phase.
    _roster_ids = sorted(row[0] for row in PRE_OUTWARD_FIRE_ROSTER)
    by_phase: Dict[str, List[Gate]] = {}
    for gate in gates:
        by_phase.setdefault(gate.first_evaluable_phase, []).append(gate)

    for phase in PHASES:
        phase_gates = by_phase.get(phase, [])
        roster_only = [
            row for row in PRE_OUTWARD_FIRE_ROSTER
            if row[0] not in registered_ids
            and first_evaluable_phase(tuple(row[2])) == phase
        ]
        lines.append("")
        lines.append("── phase %s — %d gate(s), %d later check(s) ──"
                     % (phase, len(phase_gates), len(roster_only)))
        if not phase_gates and not roster_only:
            # An empty boundary SAYS it is empty, for the reason --list already
            # says it: printing nothing is ambiguous between "no gates here"
            # and "the listing broke", and three boundaries stood empty for
            # months behind exactly that blank.
            lines.append("  (0 gates registered at %s — nothing in this table "
                         "checks this boundary)" % phase)
            continue
        for gate in phase_gates:
            lines.append("")
            lines.append("  [%s] %s   (%s)"
                         % (ROW_REGISTERED, gate.gate_id, gate.refusal_class))
            lines.extend(_wrap("inputs", ", ".join(gate.required_inputs) or "(none)"))
            lines.extend(_wrap("verifier", getattr(gate.verifier, "__name__",
                                                   repr(gate.verifier))))
            if gate.mandatory_revalidation_phase:
                lines.extend(_wrap("revalidates at", gate.mandatory_revalidation_phase))
            lines.extend(_wrap("harm", gate.harm))
            lines.extend(_wrap("result meaning", gate.result_meaning))
            lines.extend(_wrap("cure", gate.cure))
        for gate_id, refusal_class, inputs, _description in roster_only:
            #: The canonical reader, not a tolerant lookup. `_table_facts` is
            #: the both-ways symmetry guard, but it was reached ONLY from
            #: register_pre_outward_fire_gates — which build_registry skips
            #: whenever fire_verifiers is None, i.e. in exactly the mode that
            #: RENDERS this table. So a roster row with no facts entry refused
            #: at registration and rendered "(none declared)" here, exiting 0.
            #: One fact, two readers, and the lenient one was the one the
            #: operator sees.
            facts = _table_facts(PRE_OUTWARD_FIRE_GATE_FACTS, _roster_ids,
                                 "PRE_OUTWARD_FIRE_ROSTER", gate_id)
            lines.append("")
            lines.append("  [%s] %s   (%s)" % (ROW_LATER_CHECK, gate_id, refusal_class))
            lines.extend(_wrap("inputs", ", ".join(inputs) or "(none)"))
            lines.extend(_wrap("verifier", "supplied by tropo-publish-release.py "
                                           "against its staged world"))
            #: Subscript, not .get: _table_facts guarantees the row exists,
            #: and a tolerant accessor here is what re-opens the hole.
            lines.extend(_wrap("harm", facts["harm"]))
            lines.extend(_wrap("result meaning", facts["result_meaning"]))
            lines.extend(_wrap("cure", facts["cure"]))
            lines.extend(_wrap("runs at", "the fire boundary — NOT certified by "
                                          "this preflight and NOT passed: "
                                          "python3 vault/tools/tropo-publish-release.py "
                                          "preflight --version <v>"))

    lines.append("")
    lines.append("── separately unbuilt ──")
    for row in UNBUILT_CHECKS:
        lines.append("")
        lines.append("  [%s] %s   (owner: %s)" % (ROW_UNBUILT, row["id"], row["owner"]))
        lines.extend(_wrap("harm", row["harm"]))
        lines.extend(_wrap("result meaning", "No guard evaluates this. It is "
                                             "neither passed nor skipped — it "
                                             "does not exist yet."))
        lines.extend(_wrap("cure", row["cure"]))

    lines.append("")
    lines.append("── instruments (the other half of what this release owes) ──")
    if selection is None:
        #: The old text told the operator to "pass a plan/run" and named an
        #: internal function as the thing that would render them — a noun to
        #: resolve and a function no operator can call. Rule 1: the runnable
        #: command, or the exact missing input.
        lines.append("  NOT SHOWN — this catalogue was generated without a "
                     "release plan, so the instrument half is missing from it. "
                     "The instruments are NOT satisfied; they are simply not "
                     "listed here.")
        lines.append("  To see them, generate the catalogue against a plan:")
        lines.append("      python3 vault/tools/tropo-release-preflight.py "
                     "--requirements --vault . --plan-uid <the release plan>")
    else:
        from lib import release_verify as _release_verify
        lines.extend("  " + line for line in
                     _release_verify.requirement_lines(selection))

    lines.append("")
    lines.append("%d registered gate(s), %d later check(s), %d separately unbuilt."
                 % (len(gates),
                    len([r for r in PRE_OUTWARD_FIRE_ROSTER
                         if r[0] not in registered_ids]),
                    len(UNBUILT_CHECKS)))
    #: Repeated at the bottom because the reader who most needs it is the one
    #: who scrolled 400 lines and arrived here with a count in front of them.
    #: A count of checks at the end of a long table reads like a score.
    lines.append("None of the above ran. These are counts of what EXISTS to be "
                 "checked, not results.")
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the release gates for one truthful boundary."
    )
    parser.add_argument("--phase", default=None,
                        choices=list(PHASES) + ["all"],
                        help="a boundary, or 'all' to report every boundary in "
                             "one pass. Required unless --requirements.")
    parser.add_argument(
        "--requirements", action="store_true",
        help="print the generated requirements table — every registered guard "
             "with its phase, inputs, harm, verifier, result meaning and cure, "
             "plus the fire-boundary rows as later checks and F6 as separately "
             "unbuilt — and exit. F1 §4: this is the ONE requirements view; a "
             "handwritten table anywhere else is the second list the contract "
             "forbids, so RELEASING.md and the freeze view read THIS output.",
    )
    parser.add_argument(
        "--vault", default=".", help="vault root (default: current directory)"
    )
    parser.add_argument("--candidate-source-root", default=None,
                        help="Explicit clean source checkout for sealed candidate reuse; --vault retains live release authority")
    parser.add_argument(
        "--run-dir",
        help="release run folder; gate evidence is appended to preflight.jsonl",
    )
    parser.add_argument(
        "--list", action="store_true", help="list the gates for this phase and exit"
    )
    parser.add_argument(
        "--plan-uid",
        help="the release plan to evaluate against. Omitted, only the gates "
             "needing no plan can fire.",
    )
    parser.add_argument("--version-string", default="")
    parser.add_argument(
        "--activation-uid", default=None,
        help="the release activation whose run minted the Pipeline Activation Key; "
             "omitted, build-activation-key reports skipped-inputs-absent (v1.95 Spine B)",
    )
    parser.add_argument(
        "--extracted-tree", default=None,
        help="an assembled box for the candidate gates to judge (the box/ under "
             "tropo-build-candidate-box.py --out). Omitted, all twelve candidate "
             "gates report skipped-inputs-absent — which was their ONLY possible "
             "outcome from this CLI before this flag existed, because nothing but "
             "the build's own in-process path could supply the one input they all "
             "declare. (metis-g124, 2026-09-07, measured before cured.)",
    )
    parser.add_argument(
        "--governed-uids-from-commit", default=None, metavar="REV",
        help="derive the governed-uid set from a COMMIT instead of the source tree's "
             "index, for build-doc-currency's uid arm. The set comes from "
             "lib/commit_rows.CommitRowSource over --vault's git directory at REV — the "
             "same provider tropo-release-folder uses, never a second one. OPTIONAL and "
             "inert: omitted, nothing about this run changes and no git is touched. It "
             "exists so a clean checkout with no index (every CI checkout — the file is "
             "gitignored) can run the uid arm without first rebuilding a studio index it "
             "does not need. REFUSES when REV yields zero uids: a silently-supplied empty "
             "set makes the arm evaluate nothing and pass, which is the blindness this "
             "flag exists to remove, not a state to tolerate. (AC11, dev-spec "
             "f01509d2252a; shape and its four conditions ruled by Argus A183.)",
    )
    args = parser.parse_args(argv)

    vault = Path(args.vault).resolve()
    #: S9-11: registration refuses through ReleaseGateError — a roster row
    #: missing its facts, a fact for a gate no roster names, a duplicate id.
    #: Unwrapped, that reached the operator as a bare traceback while the tool
    #: has an exit class for exactly this. Same handler shape, same prefix and
    #: same code as the one on the execution path below; placed here because
    #: --requirements, --list and --phase all run after this line.
    try:
        registry = build_registry()
    except ReleaseGateError as exc:
        print("[MISUSE] %s" % exc, file=sys.stderr)
        return EXIT_MISUSE

    if args.requirements:
        # F1 §4. The selection is passed only when the caller named a plan: a
        # requirements view that INVENTED a claim policy in order to fill the
        # instrument half would be exactly the second, disagreeing list this
        # function exists to remove.
        selection = None
        if args.plan_uid:
            try:
                from lib import release_verify as _release_verify
                plan = gate_inputs.build_context(
                    vault, args.plan_uid, version_string=args.version_string,
                ).get("release_plan")
                if isinstance(plan, dict):
                    selection = _release_verify.selection_for_plan(plan)
            except Exception as exc:  # noqa: BLE001 — a view, never a verdict
                print("[WARN] claim selection could not be evaluated for "
                      "--plan-uid %s (%s: %s); the instrument rows are omitted "
                      "rather than guessed."
                      % (args.plan_uid, type(exc).__name__, exc), file=sys.stderr)
        #: The render refuses through the SAME class as registration, now that
        #: the roster/facts symmetry guard is reached from here too (S9-3).
        #: Without this arm the very hole S9-3 closed would reappear as a bare
        #: traceback instead of the tool's own misuse class — a fix whose
        #: failure mode is a crash is only half a fix.
        try:
            rendered = list(render_requirements_table(registry, selection=selection))
        except ReleaseGateError as exc:
            print("[MISUSE] %s" % exc, file=sys.stderr)
            return EXIT_MISUSE
        for line in rendered:
            print(line)
        return EXIT_OK

    if args.phase is None:
        print("[MISUSE] --phase is required unless --requirements is given.",
              file=sys.stderr)
        return EXIT_MISUSE

    if args.list:
        listed = registry.gates_for_phase(args.phase)
        for gate in listed:
            print(
                "%-30s %-34s inputs=%s"
                % (gate.gate_id, gate.refusal_class, ",".join(gate.required_inputs))
            )
        if not listed and args.phase != "pre-outward-fire":
            # Stream 1 AC1: an empty boundary says so. Printing nothing is
            # ambiguous between "no gates here" and "the listing broke", and
            # three boundaries stood empty for months behind that blank.
            print("(0 gates registered at %s)" % args.phase)
        if args.phase == "pre-outward-fire":
            # S3 AC1 (176a8995): the roster is declared here but its verifiers
            # live with the publisher's staged world; list it, and say where it runs.
            for gate_id, refusal_class, inputs, _description in PRE_OUTWARD_FIRE_ROSTER:
                print(
                    "%-24s %-28s inputs=%s  (runs via: tropo-publish-release.py "
                    "preflight --version <v>)"
                    % (gate_id, refusal_class, ",".join(inputs))
                )
        return EXIT_OK

    # v1.92 Stream 3 AC1/AC2 (61f3153a). This built a context of exactly
    # source_tree and shipped_tool_corpus, so six of seven lock-static gates
    # reported SKIPPED-INPUTS-ABSENT and the command exited 0 having evaluated
    # one precondition. The gates declared what they needed and nothing read it.
    # `shipped_tool_corpus` is the STUDIO ROOT now: verify commands are
    # studio-relative, and rooting them at vault/tools made
    # lock-verify-commands-runnable refuse on files that exist.
    try:
        context = gate_inputs.build_context(
            vault, args.plan_uid, version_string=args.version_string,
            activation_uid=args.activation_uid,
            extracted_tree=args.extracted_tree,
            source_root=args.candidate_source_root,
        )
    except gate_inputs.GateInputError as exc:
        # An input that cannot be read is operational, never a verdict.
        print("[OPERATIONAL] %s" % exc, file=sys.stderr)
        return EXIT_OPERATIONAL

    # AC11 (dev-spec f01509d2252a), shape A with Argus A183's four conditions. The whole
    # block is inside this `if`: omit the flag and nothing here executes, no git runs, and
    # `commit_rows` is never imported — the flag is inert, not merely defaulted. That is
    # condition (a), and a test runs this tool with no flag in a tree with no git to prove
    # it rather than assert it.
    if args.governed_uids_from_commit:
        try:
            commit_rows = _load_commit_rows()
            with commit_rows.CommitRowSource(
                    str(vault / ".git"), args.governed_uids_from_commit) as source:
                governed = source.governed_uids()
        except Exception as exc:  # noqa: BLE001 — a set that cannot be derived is operational
            print("[OPERATIONAL] --governed-uids-from-commit %s: %s: %s"
                  % (args.governed_uids_from_commit, type(exc).__name__, exc),
                  file=sys.stderr)
            return EXIT_OPERATIONAL
        # CONDITION (c): refuse loudly on zero rather than supply an empty set. Supplied
        # empty, `doc_currency_problems` classifies no token as a governed uid and the arm
        # passes having examined nothing — the exact blindness this flag removes. A commit
        # that yields no governed uids is a broken input, never a clean run.
        if not governed:
            print("[MISUSE] --governed-uids-from-commit %s yielded ZERO governed uids. "
                  "Supplied empty, the doc-currency uid arm would classify no token and "
                  "pass having examined nothing. Check the rev names a commit in this "
                  "repository and that it carries vault/files."
                  % args.governed_uids_from_commit, file=sys.stderr)
            return EXIT_MISUSE
        context["governed_uids"] = governed
        print("governed uids: %d derived from %s (no index read)"
              % (len(governed), args.governed_uids_from_commit[:12]))

    phases = list(PHASES) if args.phase == "all" else [args.phase]
    outcomes = []
    phase_of: Dict[str, str] = {}
    final_incomplete = False
    try:
        for phase in phases:
            phase_outcomes = registry.run_phase(phase, context)
            print("--- release preflight: %s (%d gate(s)) ---"
                  % (phase, len(phase_outcomes)))
            if not phase_outcomes and phase != "pre-outward-fire":
                print("(0 gates registered at %s)" % phase)
            for outcome in phase_outcomes:
                print("[%s] %s — %s"
                      % (outcome.verdict.upper(), outcome.gate_id, outcome.detail))
            if phase == "pre-outward-fire":
                final_incomplete = not phase_outcomes or any(
                    o.verdict == VERDICT_SKIPPED for o in phase_outcomes)
                if final_incomplete:
                    print(
                        "[OPERATIONAL] Final-fire checks did not all execute. "
                        "Run the publisher with its staged context: "
                        "python3 vault/tools/tropo-publish-release.py preflight "
                        "--version <version>.",
                        file=sys.stderr,
                    )
            for outcome in phase_outcomes:
                #: First boundary a gate answered at. Phases run in dependency
                #: order, so this is what lets the summary below order the
                #: blockers truthfully instead of guessing at dependencies.
                phase_of.setdefault(outcome.gate_id, phase)
            outcomes.extend(phase_outcomes)
    except ReleaseGateError as exc:
        print("[MISUSE] %s" % exc, file=sys.stderr)
        return EXIT_MISUSE

    if args.run_dir:
        path = write_evidence(Path(args.run_dir), args.phase, outcomes, registry,
                              tree_commit=context.get("tree_commit"),
                              source_binding=context.get("source_binding"))
        print("evidence: %s" % path)

    unreached = registry.unreached_gates(phases)
    if unreached and (args.phase == "all" or args.phase == PHASES[-1]):
        print(
            "[WARN] %d registered gate(s) were never scheduled: %s"
            % (len(unreached), ", ".join(g.gate_id for g in unreached))
        )

    #: THE SUMMARY, AND WHY THERE NOW IS ONE (task f015f14e32e7, Mike's rule 3,
    #: 2026-09-12). Until here this command printed one line per gate and then
    #: returned an exit code, with no summary at all. A Haiku reader given that
    #: output could not say whether it had succeeded, and named the reason
    #: exactly: the failures arrive mixed together in registry order, with no
    #: priority and no sequence, and the bootstrap error that makes the other
    #: rows uninterpretable was buried at the very end.
    #:
    #: The ordering is honest rather than clever. Phases run in dependency
    #: order and `phase_of` records the boundary each gate answered at, so
    #: listing blockers in phase order IS listing them in the order they have
    #: to be fixed — an earlier boundary genuinely blocks a later one. No
    #: dependency graph is invented, because none exists to read.
    cures = {gate.gate_id: gate.cure for gate in registry.all_gates()}
    refused = [o for o in outcomes if o.verdict == VERDICT_REFUSED]
    errored = [o for o in outcomes if o.verdict == VERDICT_ERROR]
    skipped = [o for o in outcomes if o.verdict == VERDICT_SKIPPED]
    passed = [o for o in outcomes if o.verdict == VERDICT_PASS]

    print("")
    print("=" * 78)
    blocking = refused + errored
    if blocking:
        print("RESULT — NOT READY. %d check(s) must be resolved before this "
              "boundary is clear." % len(blocking))
    elif skipped or final_incomplete:
        print("RESULT — NOTHING REFUSED, but not everything ran. Checks that "
              "did not run have NOT passed.")
    else:
        print("RESULT — CLEAR. Every check that ran, passed.")
    print("  %d passed · %d refused · %d errored · %d could not run"
          % (len(passed), len(refused), len(errored), len(skipped)))

    if blocking:
        print("")
        print("FIX THESE IN ORDER — each sits at an earlier boundary than the "
              "one below it, so a later one may resolve itself once an earlier "
              "one is fixed:")
        for n, outcome in enumerate(blocking, 1):
            print("")
            print("  %d. %s   [boundary: %s]"
                  % (n, outcome.gate_id, phase_of.get(outcome.gate_id, "unknown")))
            print("     what happened: %s" % (outcome.detail or "(no detail given)"))
            cure = cures.get(outcome.gate_id)
            print("     what to do:    %s" % (cure or
                  "no cure is declared for this gate — read its entry in "
                  "`--requirements` and report the missing cure."))

    if skipped:
        print("")
        print("DID NOT RUN — these are NOT passes; nothing was verified:")
        for outcome in skipped:
            print("  · %s [%s] — %s"
                  % (outcome.gate_id, phase_of.get(outcome.gate_id, "unknown"),
                     outcome.detail or "(no detail given)"))

    print("")
    if blocking:
        print("NEXT — fix number 1 above, then re-run this exact command. The "
              "list is re-derived each run, so it will shrink as you go.")
    elif skipped:
        print("NEXT — supply what the skipped checks need (each line above says "
              "what was missing), then re-run this exact command.")
    else:
        print("NEXT — this boundary is clear; continue with the release "
              "procedure in RELEASING.md.")
    print("  The full catalogue of every check, with harms and cures: "
          "python3 vault/tools/tropo-release-preflight.py --requirements --vault .")
    print("  Exit codes: %d clear · %d something refused · %d could not run or "
          "errored · %d this command was called wrongly"
          % (EXIT_OK, EXIT_REFUSED, EXIT_OPERATIONAL, EXIT_MISUSE))
    print("=" * 78)

    if refused:
        return EXIT_REFUSED
    if errored:
        return EXIT_OPERATIONAL
    if final_incomplete:
        return EXIT_OPERATIONAL
    return EXIT_OK


if __name__ == "__main__":
    try:
        from lib import tool_run  # invocation telemetry, f015cb578f43 (exit unchanged)
    except ImportError:  # no Studio lib/ beside this copy: run as before the wrap
        tool_run = None
    if tool_run:
        tool_run.run(main, __file__)
    else:
        sys.exit(main())
