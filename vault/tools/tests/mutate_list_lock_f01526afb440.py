#!/usr/bin/env python3
"""Task f01526afb440 (concurrent list writes lose rows) — the mutation harness.

Each mutation is a slip a person could make in the cure, written as that slip. The
harness copies the tools and the tests into a throwaway directory, applies ONE named
mutation, runs ONE named test there, and reports that test's verdict. The real tree is
never edited.

    python3 -B tests/mutate_list_lock_f01526afb440.py --mutation NAME --test DOTTED.TEST
        exit 0 when the test passed, 1 when it failed BY ASSERTION, 2 when it errored,
        timed out, or an anchor did not match exactly once (a red by crash proves
        nothing, so it is never reported as a caught mutation).
    python3 -B tests/mutate_list_lock_f01526afb440.py --all
        the unmutated copy must be green, then every mutation must turn its own test red
        by assertion and leave its pair green; exit 0 only then.
    python3 -B tests/mutate_list_lock_f01526afb440.py --list

Run from vault/tools.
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
T = "tests.test_list_concurrent_writes_f01526afb440."

_WITH_LOCK = ("    with _list_lock(args, data_path):\n"
              "        rows = rebase(list_rows.read_rows(data_path))\n"
              "        _save(data_path, header, rows)\n")

# name -> (file under vault/tools, [(anchor, replacement), ...], the test it must turn red, its pair)
MUTATIONS = {
    # (a) The lock call is deleted; the comment above it, which still says the write is
    # under the lock, is kept.
    "lock-call-deleted": (
        "tropo-list.py",
        [(_WITH_LOCK,
          "    rows = rebase(list_rows.read_rows(data_path))\n"
          "    _save(data_path, header, rows)\n")],
        T + "BoundedWait.test_a_writer_that_cannot_get_the_lock_fails_loudly_and_writes_nothing",
        T + "NoLostRow.test_CONTROL_a_single_writer_still_lands_and_is_fast"),
    # (b) The temporary file is still written; the rename over the data file is dropped.
    "rename-dropped": (
        "lib/list_rows.py",
        [("        os.replace(temporary, p)\n", "")],
        T + "NoTornFile.test_a_write_killed_at_any_point_leaves_the_old_file_or_the_new_one",
        T + "BoundedWait.test_a_writer_that_cannot_get_the_lock_fails_loudly_and_writes_nothing"),
    # (c) The change event is sent first and the row written after it.
    "emit-before-write": (
        "tropo-list.py",
        [(_WITH_LOCK,
          "    _early = (_send_change(list_uid, row, actor, actor_source)\n"
          "              if working and is_change and actor else None)\n" + _WITH_LOCK),
         ("    event_uid, error = _send_change(list_uid, row, actor, actor_source)\n"
          "    _refresh_release_pages(",
          "    event_uid, error = _early or _send_change(list_uid, row, actor, actor_source)\n"
          "    _refresh_release_pages(")],
        T + "EventsMatchFile.test_a_write_refused_at_the_lock_sends_no_event",
        T + "EventsMatchFile.test_CONTROL_one_landed_write_sends_exactly_one_matching_event"),
    # (d) The lock is taken without a with-block and so held until _record_gesture returns:
    # across the index refresh, the release pages and the event emit.
    "lock-held-across-emit": (
        "tropo-list.py",
        [(_WITH_LOCK,
          "    _held = _list_lock(args, data_path)\n"
          "    _held.__enter__()\n"
          "    rows = rebase(list_rows.read_rows(data_path))\n"
          "    _save(data_path, header, rows)\n")],
        T + "LockScope.test_the_lock_is_free_during_the_event_the_index_refresh_and_the_release_pages",
        T + "LockScope.test_CONTROL_the_lock_is_held_while_the_file_is_replaced"),
    # (e) The rows are re-read just before the lock instead of inside it.
    "reread-before-lock": (
        "tropo-list.py",
        [(_WITH_LOCK,
          "    fresh = list_rows.read_rows(data_path)\n"
          "    with _list_lock(args, data_path):\n"
          "        rows = rebase(fresh)\n"
          "        _save(data_path, header, rows)\n")],
        T + "NoLostRow.test_writers_queued_behind_the_lock_all_land",
        T + "NoLostRow.test_CONTROL_a_single_writer_still_lands_and_is_fast"),
    # (f) The list write takes the workspace lock (`ignition.lock`) again, the ignitions' lock,
    # instead of its own: the path argument is dropped. Talos T127's ruling on the builder's question 1.
    "workspace-lock-taken-again": (
        "tropo-list.py",
        [("timeout_s=max(0.0, _lock_deadline(args) - time.monotonic()), path=held))\n",
          "timeout_s=max(0.0, _lock_deadline(args) - time.monotonic())))\n")],
        T + "LockScope.test_the_workspace_lock_is_free_while_the_file_is_replaced",
        T + "NoLostRow.test_CONTROL_a_single_writer_still_lands_and_is_fast"),
    # (g) The replace forgets the mode of the file it replaces: a private list becomes world-readable.
    "mode-not-kept": (
        "lib/list_rows.py",
        [("                os.fchmod(stream.fileno(), kept)\n", "                pass\n")],
        T + "TheFileKeepsItsMode.test_an_existing_files_mode_is_kept_by_a_rewrite",
        T + "TheFileKeepsItsMode.test_control_a_new_file_gets_the_mode_a_plain_write_gave"),
    # (h) The bound starts when the gesture starts planning, not when it asks for the lock (review R1).
    "bound-starts-at-planning": (
        "tropo-list.py",
        [("    import time\n    while True:\n        try:\n            return plan()\n",
          "    import time\n    _lock_deadline(args)\n    while True:\n        try:\n            return plan()\n")],
        T + "TheBoundRunsFromTheLockRequest.test_planning_time_does_not_come_out_of_the_lock_wait",
        T + "TheBoundRunsFromTheLockRequest.test_control_the_bound_still_ends_a_wait_that_runs_too_long"),
    # (i) The replace is made over the link, not its target (review R2).
    "symlink-replaced-by-a-file": (
        "lib/list_rows.py",
        [("    p = Path(os.path.realpath(requested))\n", "    p = requested\n")],
        T + "TheReplaceKeepsWhatThePlainWriteKept.test_a_symlinked_data_file_is_written_through_and_the_link_stays",
        T + "TheReplaceKeepsWhatThePlainWriteKept.test_control_a_plain_file_is_still_replaced_not_linked"),
    # (j) The writable check is dropped, so a read-only file is rewritten because its folder is writable (review R3).
    "read-only-file-rewritten": (
        "lib/list_rows.py",
        [("    if p.exists() and not os.access(p, os.W_OK):\n", "    if False:\n")],
        T + "TheReplaceKeepsWhatThePlainWriteKept.test_a_read_only_data_file_is_refused_and_left_alone",
        T + "TheReplaceKeepsWhatThePlainWriteKept.test_control_a_writable_file_still_takes_the_rewrite"),
    # (k) Argus's gate mutation: a gesture re-plans only when its row is GONE, not when another writer changed it, so
    # a later writer's stale copy of the row replaces the earlier writer's change.
    "replan-only-for-a-missing-row": (
        "tropo-list.py",
        [("        if current != before:\n"
          "            raise _Replan(f\"row {before.get('item_id')} changed after this gesture read it\", data_path)\n",
          "        if current is None:\n"
          "            raise _Replan(f\"row {before.get('item_id')} changed after this gesture read it\", data_path)\n")],
        T + "NoLostRow.test_two_sets_of_different_fields_on_one_row_keep_both",
        T + "NoLostRow.test_CONTROL_a_delayed_writer_alone_still_lands"),
    # (l) The same slip in rank: the moved row is the stale copy, so a set made while the rank waited is overwritten.
    "rank-replans-only-for-a-missing-row": (
        "tropo-list.py",
        [("        if current != before or len(fresh) != len(ordered):\n", "        if current is None:\n")],
        T + "NoLostRow.test_a_set_then_a_rank_of_the_same_row_keep_both",
        T + "NoLostRow.test_CONTROL_a_delayed_writer_alone_still_lands"),
}


def _stage(work: Path) -> Path:
    tools = work / "studio" / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    # ListStudio mints a real list from the capsules and templates.
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (tools.parent / "files").mkdir(parents=True)
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    studio = work / "studio"
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    # The ignore tests read this Studio's .gitignore and the customer template, so the copy carries both.
    shutil.copy2(SRC.parents[1] / ".gitignore", studio / ".gitignore")
    template = studio / "vault" / "templates" / "root-docs"
    template.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC.parent / "templates" / "root-docs" / "gitignore", template / "gitignore")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=900)
    except subprocess.TimeoutExpired:
        return None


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
    rel, edits, *_ = MUTATIONS[name]
    path = tools / rel
    text = path.read_text(encoding="utf-8")
    for old, new in edits:
        if text.count(old) != 1:
            return f"anchor for {name!r} appears {text.count(old)} times in {rel}, not once"
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")
    return None


def _first_assertion(done: subprocess.CompletedProcess | None) -> str:
    if done is None:
        return "(timed out)"
    for line in done.stderr.splitlines():
        if line.startswith("AssertionError"):
            return line[:220]
    return "(no assertion line)"


def one(name: str, test: str) -> int:
    with tempfile.TemporaryDirectory(prefix="mutate-f01526afb440-") as tmp:
        tools = _stage(Path(tmp))
        broken = _apply(tools, name)
        if broken:
            print(f"BROKEN MUTATION: {broken}")
            return 2
        done = _run(tools, test)
        verdict = _verdict(done)
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed", "FAILED by assertion", "ERROR")[verdict])
    if verdict == 1:
        print(f"  {_first_assertion(done)}")
    return verdict


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f01526afb440-") as tmp:
        tools = _stage(Path(tmp))
        base = _verdict(_run(tools, T[:-1]))
        print("baseline (unmutated copy, whole module):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (rel, _edits, test, pair) in MUTATIONS.items():
            path = tools / rel
            original = path.read_text(encoding="utf-8")
            broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair)) if pair else 0
            finally:
                path.write_text(original, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  (pair {pair.rsplit('.', 1)[-1]}: "
                  f"{('green', 'red', 'error')[pair_verdict]})")
            if verdict == 1:
                print(f"                {_first_assertion(done)}")
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--mutation", choices=sorted(MUTATIONS))
    parser.add_argument("--test")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, (_rel, _edits, test, _pair) in MUTATIONS.items():
            print(f"{name:24} {test}")
        return 0
    if args.all:
        return every()
    if not (args.mutation and args.test):
        parser.error("give --mutation and --test, or --all, or --list")
    return one(args.mutation, args.test)


if __name__ == "__main__":
    sys.exit(main())
