#!/usr/bin/env python3
"""v1.102 spec B f0153c38450b — the mutation harness, shipped with the tests.

Each mutation is a regression a real hand could make, and each removes one mechanism spec B
exists for (test-spec f0151c8939a0, "Named mutations"). The harness copies vault/tools, the
capsules (with mint-registry.json) and .tropo/scripts into a throwaway Studio, applies ONE named
mutation, runs ONE named test METHOD there (never a class), and exits with that method's verdict.
The real tree is never edited. The Studio root is derived from this file, because the child
environment is stripped of GIT_* and TROPO_*.

    python3 -B vault/tools/tests/mutate_v1102_rest_b_f0153c38450b.py --mutation NAME --test DOTTED.METHOD
        runs the method's unmutated baseline first and exits 2 unless it is green; then exits
        0 when the mutated method passed, 1 when it failed BY ASSERTION, 2 when it errored,
        timed out, ran zero tests, or the mutation's anchor did not match exactly once (a red
        by crash proves nothing, so it is never reported as a caught mutation).
    python3 -B vault/tools/tests/mutate_v1102_rest_b_f0153c38450b.py --all
        the unmutated module must be green, then every control must turn its method red by
        assertion; exit 0 only then.
    python3 -B vault/tools/tests/mutate_v1102_rest_b_f0153c38450b.py --list
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]           # vault/tools
MODULE = "tests.test_v1102_rest_b_f0153c38450b"
T = MODULE + "."
CLOSE = "tropo-close-task.py"
QUERY = "tropo-query-events.py"

# name -> (file under vault/tools, anchor (must match exactly once), replacement)
MUTATIONS = {
    # --- AC1 -------------------------------------------------------------------------------
    "two-step-write": (
        CLOSE,
        "    new_lines = rewrite_front_matter(lines, fields)\n",
        "    first = {key: fields[key] for key in (\"status\", \"resolution\")}\n"
        "    write_once(path, \"---\\n\" + \"\\n\".join(rewrite_front_matter(lines, first)) + rest)\n"
        "    raise RuntimeError(\"injected failure between the two writes\")\n"
        "    new_lines = rewrite_front_matter(lines, fields)\n"),
    "emit-removed": (
        CLOSE,
        "    event_uid, error = emit_close(actor, event_data(uid, values))\n",
        "    event_uid, error = \"unrecorded\", \"\"\n"),
    "approver-checked-against-actor": (
        CLOSE,
        "    executors = []\n"
        "    if front.get(\"owner\"):\n"
        "        executors.append((\"owner\", str(front[\"owner\"])))\n"
        "    for row in front.get(\"accepted_by\") or []:\n"
        "        if isinstance(row, dict) and row.get(\"accepted_by_uid\"):\n"
        "            executors.append((\"accepted_by_uid\", str(row[\"accepted_by_uid\"])))\n",
        "    executors = ([(\"closing actor\", sys.argv[sys.argv.index(\"--as\") + 1])]\n"
        "                 if \"--as\" in sys.argv else [])\n"),
    "unresolved-executor-unwarned": (
        CLOSE,
        "        if principal is None:\n"
        "            warnings.append(f\"Check 22: the {role} {name!r} resolves to no active principal, so it \"\n"
        "                            f\"was not compared with the approver {approver!r}\")\n",
        "        if principal is None:\n"
        "            continue   # dropped, as the validator's function drops it\n"),
    # sa.skeptic 228 (beyond the test-spec's 19): the three partial regressions it found green.
    "executor-compared-by-name": (
        CLOSE,
        "        elif principal == resolved:\n",
        "        elif name.lower() == str(approver).lower():   # the strings, not the principals\n"),
    "mode-not-kept": (
        CLOSE,
        "        os.chmod(tmp_path, mode)\n",
        ""),
    "null-field-written": (
        CLOSE,
        "    fields.update({\"evidence\": evidence, \"close_change_id\": change_id,\n",
        "    fields.update({\"closed_note_null\": None, \"evidence\": evidence, \"close_change_id\": change_id,\n"),
    # Mike's ruling on RB7 (2026-09-28): the human refusal names the agent's path at a person's word.
    "human-refusal-names-no-agent-path": (
        CLOSE,
        "                      f\"closes a task in the cockpit (tropo-app's close route). If {actor} \"\n"
        "                      f\"told you to close it, close it as yourself and name them: --as <agent> \"\n"
        "                      f\"--approver {party} --note \\\"<their words>\\\" (Mike's ruling on RB7).\")\n",
        "                      f\"closes a task in the cockpit (tropo-app's close route).\")\n"),
    # --- AC2 -------------------------------------------------------------------------------
    "verifier-warning-silenced": (
        CLOSE,
        "    if not verifier:\n",
        "    if False:\n"),
    "idempotency-removed": (
        CLOSE,
        "        return matching_close(uid, path, text, front, resolution, actor, party)\n",
        "        pass\n"),
    "hand-close-backfilled": (
        CLOSE,
        "    if not change_id:\n",
        "    if False:\n"),
    "stale-close-mark-trusted": (
        CLOSE,
        "    if stored is not None and any(",
        "    if False and stored is not None and any("),
    "lost-emit-not-resent": (
        CLOSE,
        "    event_uid, error = emit_close(actor, event_data(uid, stored))\n",
        "    event_uid, error = \"unrecorded\", \"\"\n"),
    "resend-by-other-actor": (
        CLOSE,
        "    if maker_party != party:\n",
        "    if False:\n"),
    "event-matched-by-work-alone": (
        CLOSE,
        "        if data.get(\"close_change_id\") != change_id:\n",
        "        if data.get(\"work\") != sys.argv[1]:   # type and work, not the close's id\n"),
    "illegal-move-accepted": (
        CLOSE,
        "             if m.to_state == closed and m.from_state == status and m.resolution == resolution]\n",
        "             if m.to_state == closed and m.resolution == resolution]\n"),
    # --- AC3 -------------------------------------------------------------------------------
    "work-reference-omitted": (
        CLOSE,
        "\"--lifecycle\", \"evergreen\", \"--work\", data[\"work\"], \"--data\", json.dumps(data)]",
        "\"--lifecycle\", \"evergreen\", \"--data\",\n"
        "            json.dumps({key: value for key, value in data.items() if key != \"work\"})]"),
    # --- AC4 -------------------------------------------------------------------------------
    "tool-writes-undeclared-field": (
        CLOSE,
        "    fields.update({\"evidence\": evidence, \"close_change_id\": change_id,\n",
        "    fields.update({\"closed_note\": args.note, \"evidence\": evidence, \"close_change_id\": change_id,\n"),
    # --- AC5 -------------------------------------------------------------------------------
    "work-filter-matches-subject": (
        QUERY,
        "        visible = work_activity.about_any(visible, [work])\n",
        "        from lib import event_types\n"
        "        visible = [event for event in visible if work in event_types.references(event)]\n"),
    "sqlite-only-source": (
        QUERY,
        "        event_union = load_union_naming_failure(VAULT_ROOT)\n",
        "        event_union = ([json.loads(line) for line in JSONL_PATH.read_text(encoding=\"utf-8\").splitlines()\n"
        "                        if line.strip()] if JSONL_PATH.exists() else [])\n"),
    "unreadable-as-empty": (
        QUERY,
        "    except HistoryUnreadable as exc:\n"
        "        print(f\"--work {work}: history unreadable, so no answer: {exc}\", file=sys.stderr)\n"
        "        return [], 1\n",
        "    except HistoryUnreadable:\n"
        "        print(f\"--work {work}: no event about it matched, in a readable history of 0 event(s)\",\n"
        "              file=sys.stderr)\n"
        "        return [], 0\n"),
    "absent-bus-reads-as-none": (
        QUERY,
        "    if not bus[\"readable\"]:\n",
        "    if False:\n"),
    "work-skips-visibility": (
        QUERY,
        "        visible = work_activity.about_any(visible, [work])\n",
        "        visible = work_activity.about_any(full_order, [work])   # around visibility\n"),
}

# (mutation, the method it must turn red by assertion): the test-spec's table, in its order.
CONTROLS = (
    ("two-step-write", T + "TaskClosesInOneGesture.test_status_and_closed_at_land_together"),
    ("emit-removed", T + "TaskClosesInOneGesture.test_one_work_linked_event"),
    ("approver-checked-against-actor", T + "TaskClosesInOneGesture.test_check_22_follows_the_capsule"),
    ("unresolved-executor-unwarned", T + "TaskClosesInOneGesture.test_check_22_follows_the_capsule"),
    ("verifier-warning-silenced", T + "CloseRefusesOnlyTheImpossible.test_close_done_without_verifier_warns"),
    ("idempotency-removed", T + "CloseRefusesOnlyTheImpossible.test_retry_is_a_no_op"),
    ("hand-close-backfilled", T + "CloseRefusesOnlyTheImpossible.test_hand_close_is_reported_never_backfilled"),
    ("stale-close-mark-trusted", T + "CloseRefusesOnlyTheImpossible.test_stale_close_change_id_is_a_hand_edit"),
    ("lost-emit-not-resent", T + "CloseRefusesOnlyTheImpossible.test_lost_emit_is_completed_from_the_record"),
    ("resend-by-other-actor", T + "CloseRefusesOnlyTheImpossible.test_lost_emit_is_completed_from_the_record"),
    ("event-matched-by-work-alone", T + "CloseRefusesOnlyTheImpossible.test_reclose_after_reopen_is_its_own_close"),
    ("illegal-move-accepted", T + "CloseRefusesOnlyTheImpossible.test_only_declared_moves_close"),
    ("work-reference-omitted", T + "ReadersSeeTheClose.test_classify_reads_found"),
    ("tool-writes-undeclared-field", T + "OneDeclarationEach.test_written_fields_are_declared"),
    ("work-filter-matches-subject", T + "EventsByWork.test_addressed_only_is_excluded"),
    ("sqlite-only-source", T + "EventsByWork.test_streams_only_studio_answers"),
    ("unreadable-as-empty", T + "EventsByWork.test_unreadable_is_not_no_history"),
    ("absent-bus-reads-as-none", T + "EventsByWork.test_absent_bus_reads_as_classify_reads_it"),
    ("work-skips-visibility", T + "EventsByWork.test_work_composes_with_visibility_and_limit"),
    ("emit-removed", T + "ComposedCloseThenQuery.test_query_finds_the_close"),
    # sa.skeptic 228's three, each a partial regression the first 20 controls left green.
    ("executor-compared-by-name", T + "TaskClosesInOneGesture.test_check_22_follows_the_capsule"),
    ("mode-not-kept", T + "TaskClosesInOneGesture.test_generated_section_and_state_kept"),
    ("null-field-written", T + "OneDeclarationEach.test_written_fields_are_declared"),
    ("human-refusal-names-no-agent-path", T + "CloseRefusesOnlyTheImpossible.test_record_resolution_and_actor_refusals"),
)


def _stage(work: Path) -> Path:
    """A throwaway Studio: vault/tools (tests included), the capsules, .tropo/scripts."""
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC.parent / "capsules", studio / "vault" / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    # The close imports the shared identity resolver from .tropo/scripts/lib at module level.
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=900)
    except subprocess.TimeoutExpired:
        return None


def _runner_lines(done: subprocess.CompletedProcess | None) -> list:
    """The child runner's own count and verdict lines, for tropo-verify to read (C4's shape,
    aff95efe1: a receipt then counts what ran instead of reading `ran None`)."""
    if done is None:
        return ["(the run timed out)"]
    return [line for line in done.stderr.splitlines()
            if line.startswith(("Ran ", "OK", "FAILED (", "AssertionError"))]


def _verdict(done: subprocess.CompletedProcess | None) -> int:
    """0 passed, 1 failed by assertion, 2 anything else (error, timeout, zero tests)."""
    if done is None:
        return 2
    lines = done.stderr.splitlines()
    ran = [line for line in lines if line.startswith("Ran ")]
    if not ran or ran[-1].startswith("Ran 0 "):
        return 2
    if done.returncode == 0:
        return 0
    summary = [line for line in lines if line.startswith("FAILED (")]
    if summary and "failures=" in summary[-1] and "errors=" not in summary[-1]:
        return 1
    return 2


def _apply(tools: Path, name: str) -> str | None:
    rel, old, new = MUTATIONS[name]
    path = tools / rel
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
    path.write_text(text.replace(old, new), encoding="utf-8")
    return None


def _method(test: str) -> str | None:
    """The refusal when `test` names a class or module instead of one method."""
    last = test.rsplit(".", 1)[-1]
    return None if last.startswith("test_") else f"--test must name one METHOD, not {test!r}"


def one(name: str, test: str) -> int:
    """The single form every AC's verify.control runs, in tropo-verify's control protocol:
    CONTROL APPLIED once the edit is in, CONTROL DID NOT APPLY when the anchor misses, CONTROL
    REFUSED for an unknown mutation, a class instead of a method, or an unmutated method that is
    not green, and the child runner's own Ran N and verdict lines (orpheus-o41's verification of
    spec B, 2026-09-28: through tropo-verify the controls read `ran None`)."""
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(sorted(MUTATIONS))}")
        return 2
    wrong = _method(test)
    if wrong:
        print(f"CONTROL REFUSED: {wrong}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f0153c38450b-") as tmp:
        tools = _stage(Path(tmp))
        baseline_run = _run(tools, test)
        if _verdict(baseline_run) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red under the "
                  f"mutation would prove nothing")
            print("\n".join(_runner_lines(baseline_run)))
            return 2
        broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        print(f"CONTROL APPLIED: {name} (1 edit in {MUTATIONS[name][0]})")
        done = _run(tools, test)
        verdict = _verdict(done)
    print("\n".join(_runner_lines(done)))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f0153c38450b-") as tmp:
        tools = _stage(Path(tmp))
        base = _verdict(_run(tools, MODULE))
        print("baseline (unmutated copy, the whole module):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, test in CONTROLS:
            path = tools / MUTATIONS[name][0]
            original = path.read_text(encoding="utf-8")
            broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                verdict = _verdict(_run(tools, test))
            finally:
                path.write_text(original, encoding="utf-8")
            missed += verdict != 1
            label = ("RED (caught)" if verdict == 1 else "GREEN (MISSED)" if verdict == 0
                     else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"controls missed: {missed} of {len(CONTROLS)} ({len(MUTATIONS)} mutations)")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mutation", help="one name --list prints; an unknown one is CONTROL REFUSED")
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, test in CONTROLS:
            print(f"{name:32} {test}")
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
