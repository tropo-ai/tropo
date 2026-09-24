"""v1.91 S2 (3fb41c99) — the ONE writer-enumerator for declared release events.

Shared by the AC1 test (test_one_writer_per_event_v191) and the AC2 validator
floor (check_release_event_writers). One question, one reader: "which lines in
the shipped tree EMIT this event?" Reference counting is not writer detection —
a file can read one event and write another (the freeze tool), and emitters
pass constants (INTENT_EVENT, PACKAGE_FROZEN_EVENT) rather than literals, so a
literal grep misses real writers while counting readers as them. A154 proved
the reference form blind by mutation against real history, same day.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Dict, List, Tuple

_WRITE_MARKERS = re.compile(
    r'make_event|append_event|\.append\(|handle\.write|\.write\(|'
    r'emit-event|write_event|\.emit\(|subprocess\.run\(|'
    r'["\']event["\']\s*:', re.IGNORECASE)
_WINDOW = 4  # lines around an event reference that may carry the write call

#: v1.91 S2 (3fb41c99): `subprocess.run(` added as a marker after
#: tropo-lock-release-plan.py's scope_locked emitter (a genuine, correctly-
#: shaped subprocess call to tropo-emit-event.py) went undetected -- ordinary
#: argument-list construction (the data dict, the is_file() guard) put more
#: than 4 lines between "tropo-emit-event.py" (which already matches
#: emit-event) and the event-type literal passed as a CLI argument. The
#: literal `emit-event` marker only fires when the tool's own filename sits
#: in the window; the call itself did not. Reshaping working code to fit a
#: line-distance heuristic is backwards -- the detector's job is to find
#: real emit sites, not to reward a particular indentation.

#: v1.91 S2 (3fb41c99): the value class excluded the hyphen character, so a
#: hyphenated event name's declared constant could never resolve as an
#: alias -- every OTHER declared event uses dots or underscores, so this
#: never fired until the first hyphenated one (release_verify.RECEIPT_KIND)
#: was declared. Found by running the detector against a real new
#: declaration, not by reading the regex.
_CONSTANT_ASSIGN = re.compile(
    r'^\s*([A-Z][A-Z0-9_]+)\s*(?::\s*str\s*)?=\s*["\']([a-z0-9._-]+)["\']',
    re.MULTILINE)


def _scan_files(roots: List[Path], registry: Path):
    for root in roots:
        if not root.is_dir():
            continue
        for py in sorted(root.rglob("*.py")):
            if py == registry:
                continue
            # tests/ directories are excluded wholesale: fixture generators
            # and reference-run scripts (e.g. sandbox_release_v1_reference_run)
            # are not shipped emitters even when the filename lacks test_.
            if "tests" in py.relative_to(root).parts[:-1]:
                continue
            try:
                yield py, py.read_text(encoding="utf-8").splitlines()
            except Exception:
                continue


#: Callees that actually emit. A writer is a CALL, not a line near one.
_EMIT_CALLEES = frozenset({
    "emit", "auto_emit", "emit_event", "make_event", "append_event",
    "write_event", "emit_crew", "broadcast",
    # `journal.append(INTENT_EVENT, checkpoint_id, ...)` is how the saga
    # primitives emit. A bare `append` was what made the OLD heuristic count
    # `notes.append(f"[WARN] ... tropo.release.published ...")` as a writer —
    # but that failed because of the four-line WINDOW, not the callee. Here the
    # event must be an ARGUMENT and match EXACTLY, and prose containing the name
    # never equals it. Dropping `append` instead would lose saga_intent and
    # saga_observed entirely: measured 2 -> 0 and 4 -> 0.
    "append",
})
#: The subprocess door: `subprocess.run([... 'tropo-emit-event.py' ... '--type', X])`.
_EMIT_TOOL = "tropo-emit-event"
_SPAWN_CALLEES = frozenset({"run", "Popen", "check_call", "check_output"})


def _callee_name(node) -> str:
    """The last name of a call's callee: `a.b.emit(` -> 'emit'."""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def _mentions_event(node, aliases) -> bool:
    """Is the event named as an ARGUMENT of this call — exactly, not inside prose?

    Exact `Constant` equality is what kills the false positive this function was
    rewritten for: `f"[WARN] ... no tropo.release.published event on the bus"` is
    a JoinedStr whose constant parts are prose CONTAINING the name, never equal
    to it. A reader mentioning an event is not a writer of it.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and child.value in aliases:
            return True
        if isinstance(child, ast.Name) and child.id in aliases:
            return True
        if isinstance(child, ast.Attribute) and child.attr in aliases:
            return True
    return False


def _ast_emit_sites(py, source: str, aliases, relative: str) -> List[Tuple[str, int]]:
    """Emit sites in one file, by parsing it rather than reading lines near it."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise
    found: List[Tuple[str, int]] = []
    for node in ast.walk(tree):
        # DOOR 1: an EVENT DICT. Several tools emit by writing the event object
        # straight into a run journal — `handle.write(json.dumps({"event":
        # "tropo.release.package_frozen", ...}))`. Constructing a dict whose
        # "event" key IS this event is an emit; no reader ever builds one.
        #
        # This door is why my first AST cut was WRONG and I only know because I
        # measured it: matching call names alone dropped package_frozen to ZERO
        # writers and candidate_invalidated to one of two. Trading a false
        # positive for false negatives is the worse bargain — the old heuristic
        # at least found the real writers.
        if isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values):
                if not (isinstance(key, ast.Constant) and key.value == "event"):
                    continue
                # THE VALUE MAY BE AN ALIAS, NOT A LITERAL, and that is the
                # normal shape rather than the exception:
                # `"event": pkg.CANDIDATE_INVALIDATED_EVENT`. Checking only for
                # a Constant here dropped a REAL writer
                # (tropo-supersede-release-package.py:350) — found by comparing
                # this resolver's count against the finding's measured two, not
                # by reading the code. The module docstring already says why the
                # alias path exists: "emitters pass constants rather than
                # literals, so a literal grep misses real writers".
                literal = isinstance(value, ast.Constant) and value.value in aliases
                alias = ((isinstance(value, ast.Name) and value.id in aliases)
                         or (isinstance(value, ast.Attribute) and value.attr in aliases))
                if literal or alias:
                    found.append((relative, node.lineno))
                    break
            continue
        if not isinstance(node, ast.Call):
            continue
        name = _callee_name(node)
        if name in _EMIT_CALLEES:
            if _mentions_event(node, aliases):
                found.append((relative, node.lineno))
            continue
        if name in _SPAWN_CALLEES:
            # The subprocess door counts only when the command IS the emit tool
            # AND the event is one of its arguments. v1.91 S2 added
            # `subprocess.run(` as a marker because tropo-lock-release-plan.py
            # emits that way; anchoring on the tool keeps that writer and drops
            # every unrelated subprocess call that merely sits near a mention.
            literals = [c.value for c in ast.walk(node)
                        if isinstance(c, ast.Constant) and isinstance(c.value, str)]
            # ANCHOR ON THE EMIT CONTRACT, not only on the tool's filename. The
            # scope_locked emitter is
            # `subprocess.run([sys.executable, str(tool), "--type", "<event>"])`
            # — the tool path is a VARIABLE, so requiring the filename as a
            # literal missed a real writer (measured 1 -> 0). `--type` is the
            # emit CLI's own flag and is present in every such call.
            anchored = any(_EMIT_TOOL in value or value == "--type" for value in literals)
            if anchored and _mentions_event(node, aliases):
                found.append((relative, node.lineno))
    return found


def emit_sites(event_name: str, studio_root: Path,
               skipped: List[str] | None = None) -> List[Tuple[str, int]]:
    """(relative-file, 1-indexed-line) pairs where event_name is EMITTED.

    Resolves constant indirection: any module-level CONSTANT = "event.name"
    assignment anywhere in the scanned tree makes that constant an alias.

    A WRITER IS A CALL THAT EMITS, RESOLVED BY PARSING — f015c03beeed. This used
    to find any line referencing the event and count it when ANY line within a
    four-line window held a write marker such as `.append(`. So
    `6342d0ca.py:476` counted as a writer of `tropo.release.published`: it is
    `notes.append(f"[WARN] ... no tropo.release.published event on the bus ...")`
    — a READER appending a warning string about the event's ABSENCE. The census
    matched a name in prose and called it an emit site, inside the instrument
    whose entire job is counting writers. "A grep is not a measurement", in the
    one place that should never learn it twice.

    A file that cannot be PARSED is named in `skipped` rather than silently
    dropped, because a skipped file could hide a real writer and this function's
    answer is a cardinality: "I could not read one of the files" and "there is
    one writer" must not print alike.
    """
    tools = studio_root / "vault" / "tools"
    registry = tools / "lib" / "release_events.py"
    roots = [tools, studio_root / ".tropo" / "scripts"]

    aliases = {event_name}
    files = list(_scan_files(roots, registry))
    for _py, lines in files:
        text = "\n".join(lines)
        for match in _CONSTANT_ASSIGN.finditer(text):
            if match.group(2) == event_name:
                aliases.add(match.group(1))

    sites: List[Tuple[str, int]] = []
    for py, lines in files:
        relative = str(py.relative_to(studio_root))
        try:
            sites.extend(_ast_emit_sites(py, "\n".join(lines), aliases, relative))
        except SyntaxError as exc:
            if skipped is not None:
                skipped.append(f"{relative}: {exc.__class__.__name__}: {exc}")
    return sorted(set(sites))
