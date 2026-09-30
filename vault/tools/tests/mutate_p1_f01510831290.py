#!/usr/bin/env python3
"""P1 f01510831290 — the mutation harness, shipped with the tests (same shape as the v1.102 slice's).

Each mutation is a regression a real hand could make, and each removes one mechanism P1 exists
for. The harness copies the tools, capsules and tests into a throwaway Studio, applies ONE named
mutation there, runs its test and the pair that must stay green, and restores. The real tree is
never edited.

    python3 -B tests/mutate_p1_f01510831290.py --all
        the unmutated baseline must be green, then every mutation must turn its own test red BY
        ASSERTION and leave its pair green; exit 0 only then. A red by error, a timeout, zero tests
        run, or an anchor that does not match exactly once is never reported as caught.
    python3 -B tests/mutate_p1_f01510831290.py --list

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
T = "tests.test_owned_single_removal_f01510831290."

# name -> (file under vault/tools, anchor, replacement, the test it must turn red, its pair)
MUTATIONS = {
    "single-removal-not-owned": (          # item 1 undone
        "lib/index_surfaces.py",
        "        incremental_owned_removal_uids=(plan.uid,),\n",
        "",
        T + "SequentialRecycle.test_every_single_recycle_leaves_the_index_and_the_full_rebuild_still_succeeds",
        T + "OverCure.test_an_owned_removal_that_also_edits_another_row_is_still_judged_by_the_guard"),
    "owned-ignores-other-rows": (          # the over-cure the ruling's control exists for (gate R4: now bytes)
        "lib/index_surfaces.py",
        "                        _encode_jsonl_rows(\n"
        "                            [row for row in rows if row.get(\"uid\") in before_union]\n",
        "                        True or _encode_jsonl_rows(\n"
        "                            [row for row in rows if row.get(\"uid\") in before_union]\n",
        T + "OverCure.test_an_owned_removal_that_also_edits_another_row_is_still_judged_by_the_guard",
        T + "OverCure.test_the_same_two_removals_untampered_both_land"),
    "dict-union-not-bytes": (              # gate R4 undone: the old surface-blind dict comparison
        "lib/index_surfaces.py",
        "                    and all(\n"
        "                        _encode_jsonl_rows(\n"
        "                            [row for row in rows if row.get(\"uid\") in before_union]\n"
        "                        )\n"
        "                        == _encode_jsonl_rows(\n"
        "                            [\n"
        "                                row\n"
        "                                for row in existing_rows_by_path[path]\n"
        "                                if row.get(\"uid\") in after_union\n"
        "                            ]\n"
        "                        )\n"
        "                        for path, rows in materialized\n"
        "                    )\n",
        "                    and all(\n"
        "                        before_union[uid] == after_union[uid]\n"
        "                        for uid in after_union\n"
        "                    )\n",
        T + "OverCure.test_a_removal_that_also_moves_another_row_to_the_archive_is_refused",
        T + "OverCure.test_an_owned_removal_that_also_edits_another_row_is_still_judged_by_the_guard"),
    "removed-superset-accepted": (         # gate R5: a removal that also drops another row
        "lib/index_surfaces.py",
        "                    removed_uids == owned_removal_uids\n",
        "                    removed_uids >= owned_removal_uids\n",
        T + "OverCure.test_a_removal_that_also_drops_another_row_is_refused",
        T + "OverCure.test_the_same_two_removals_untampered_both_land"),
    "added-row-accepted": (                # gate R5: a removal that also adds a row
        "lib/index_surfaces.py",
        "                    and set(after_union).issubset(before_union)\n",
        "",
        T + "OverCure.test_a_removal_that_also_adds_a_row_does_not_lower_the_floor",
        T + "OverCure.test_the_same_two_removals_untampered_both_land"),
    "one-recovery-for-every-refusal": (    # item 2 undone: the pre-T96 "--remove by hand"
        "tropo-recycle.py",
        '    rebuild = "python3 vault/tools/tropo-rebuild-index.py"\n',
        '    rebuild = "python3 vault/tools/tropo-rebuild-index.py"\n'
        '    return ("any", [f"Run \'{rebuild} --remove {uid}\' by hand."], [])\n',
        T + "RefusalOnStdout.test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers",
        T + "SequentialRecycle.test_every_single_recycle_leaves_the_index_and_the_full_rebuild_still_succeeds"),
    "report-on-stderr-only": (             # item 2 undone the other way: nothing on stdout
        "tropo-recycle.py",
        '    print(f"INDEX REMOVAL REFUSED {uid}: the file is recycled, but its index row is still live.")\n'
        '    print(f"  refused by: {_guard_of(refusal)}: {first_line.strip()}")\n',
        "",
        T + "RefusalOnStdout.test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers",
        T + "RecoveryByGuard.test_the_drift_guard_gets_a_full_rebuild"),
    "git-recovery-skips-commit": (         # gate R1 undone: the printed --apply meets the uncommitted deletion
        "tropo-recycle.py",
        "    land = land_others + ([_commit_step(uid, own, [p for p in landed if p in own])]\n"
        "                          if (git_backed and own) else [])\n",
        "    land = land_others\n",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps",
        T + "RefusalOnStdout.test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers"),
    "no-git-shrink-prints-override": (     # gate R2 undone: a command that can never succeed
        "tropo-recycle.py",
        "        if not git_backed:\n"
        "            return (guard, land_others, [_no_git_shrink_note(shrink_verdict)])\n",
        "",
        T + "RecoveryByGuard.test_without_git_the_shrink_guard_prints_no_command_that_cannot_succeed",
        T + "RecoveryByGuard.test_the_shrink_guard_gets_the_adjudicated_override_after_the_commit_in_git"),
    "source-inventory-unrecognised": (     # gate R3 undone: back to "unrecognised" and a --remove retry
        "tropo-recycle.py",
        "    if (\"source inventory incomplete\" in refusal\n",
        "    if False and (\"source inventory incomplete\" in refusal\n",
        T + "GitBackedRecovery.test_a_source_inventory_refusal_in_git_is_known_and_cleared",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "commit-takes-foreign-paths": (        # the shared-tree rule undone: this recycle commits a neighbour's paths
        "tropo-recycle.py",
        "    own = list(dict.fromkeys(commit_paths))\n",
        "    own = list(dict.fromkeys([*_blocking_paths(refusal), *commit_paths]))\n",
        T + "RecoveryByGuard.test_the_source_inventory_guard_is_known_and_commits_only_its_own_paths",
        T + "RecoveryByGuard.test_the_blocking_paths_are_read_from_the_refusal_in_order"),
    # The re-verification's bounded repair (argus-a202, evt 1702): one or more per item.
    "landed-deletion-refused": (           # item 1 undone: the printed step stops asking for the relaxation
        "tropo-recycle.py",
        '    flags = "".join(f" --landed-deletion {shlex.quote(p)}" for p in landed)\n',
        '    flags = ""\n',
        T + "GitBackedRecovery.test_the_printed_steps_can_run_twice",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "land-names-source-only": (            # item 1 undone: the earlier recycle's bin copy goes unnamed
        "tropo-recycle.py",
        "        landed=[path for path in own if path in sources], companions=_bin_companions(blocking),\n",
        "        landed=[path for path in own if path in sources], companions={},\n",
        T + "GitBackedRecovery.test_another_recycles_bin_copy_and_log_are_named_with_its_source",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    # The last re-verification (argus-a202, evt 1722): the guard's own verdict, and items 3-5.
    "guard-verdict-ignored": (             # item 2 undone: the guard says refuse, a plain --apply is printed
        "tropo-recycle.py",
        "    if shrink_verdict is not None and shrink_verdict.refuses:\n",
        "    if False:\n",
        T + "NoGitPastTheShrinkGuard.test_refused_rows_past_the_guard_print_no_apply_and_the_note_is_true",
        T + "RefusalOnStdout.test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers"),
    "git-override-dropped": (              # item 2 undone in git: the plain --apply the guard refuses
        "tropo-recycle.py",
        "        return (guard, land + [override], shared + [said])\n",
        "        return (guard, land + [f\"{rebuild} --apply\"], shared)\n",
        T + "GitBackedRecovery.test_two_archived_recycles_end_in_the_guards_override_not_a_plain_apply",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "guard-not-asked": (                   # item 2's class: the verdict never asked of the guard
        "tropo-recycle.py",
        "        verdict = _ask_the_shrink_guard()\n",
        "        verdict = ShrinkVerdict(False, \"\")\n",
        T + "NoGitPastTheShrinkGuard.test_an_archived_recycle_past_the_archive_guard_prints_no_apply",
        T + "RefusalOnStdout.test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers"),
    "recovery-per-refusal": (              # item 3 undone: a recovery printed per refusal goes stale
        "tropo-recycle.py",
        "                    refused.append((uid_str, refusal))\n",
        "                    refused.append((uid_str, refusal))\n"
        "                    _report_recovery([(uid_str, refusal)], moved)\n",
        T + "NoGitPastTheShrinkGuard.test_one_call_with_two_refusals_prints_one_recovery_after_both",
        T + "RecoveryByGuard.test_the_drift_guard_gets_a_full_rebuild"),
    "call-lands-only-its-last-recycle": (  # item 3 undone in git: an earlier recycle of the call left out
        "tropo-recycle.py",
        "            moved_by_this_call += moved\n",
        "            moved_by_this_call[:] = moved\n",
        T + "GitBackedRecovery.test_one_call_lands_every_recycle_it_made_in_one_commit_step",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "untracked-source-named": (            # item 4 undone: a source HEAD never held refuses step 1
        "tropo-recycle.py",
        "           if path not in sources or (git_backed and _head_tracks(path))]\n",
        "           if True]\n",
        T + "GitBackedRecovery.test_a_source_minted_after_the_last_commit_is_left_out_of_the_commit_step",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "none-under-recovery-label": (         # item 3 undone: a non-command printed under `recovery:`
        "tropo-recycle.py",
        "        print(\"  no recovery command this tool can print: see the note\")\n",
        "        print(\"  recovery:   none this tool can print (see the note)\")\n",
        T + "NoGitPastTheShrinkGuard.test_refused_rows_past_the_guard_print_no_apply_and_the_note_is_true",
        T + "RefusalOnStdout.test_a_refused_removal_prints_its_recovery_and_the_recovery_recovers"),
    "words-under-recovery-label": (        # item 3 undone for word steps: every step labelled recovery
        "tropo-recycle.py",
        "        label = \"recovery\" if step.startswith(\"python3 \") else \"by-hand\"\n",
        "        label = \"recovery\"\n",
        T + "GitBackedRecovery.test_a_source_inventory_refusal_in_git_is_known_and_cleared",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "git-backed-by-dot-git": (             # item 4 undone: a nested Studio reads as no-git
        "tropo-recycle.py",
        "    done = _git(root or VAULT_ROOT, \"rev-parse\", \"HEAD\")\n"
        "    return bool(done is not None and done.returncode == 0)\n",
        "    return ((root or VAULT_ROOT) / \".git\").exists()\n",
        T + "GitBackedRecovery.test_a_studio_nested_in_a_repository_is_git_backed_and_its_commit_step_lands",
        T + "GitBackedRecovery.test_a_drift_refusal_in_git_is_cleared_by_its_printed_steps"),
    "path-cut-at-space": (                 # item 5 undone: a blocking path cut to its last word
        "tropo-recycle.py",
        "    return [match.group(1) for match in re.finditer(r\"\\s*(.+?) \\[[^\\]]+\\](?:,|\\.|;|$)\", tail)]\n",
        "    return re.findall(r\"([^\\s,]+) \\[[^\\]]+\\]\", tail)\n",
        T + "RecoveryByGuard.test_a_blocking_path_with_spaces_is_kept_whole",
        T + "RecoveryByGuard.test_the_blocking_paths_are_read_from_the_refusal_in_order"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(SRC, tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(SRC.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(SRC / "tests", tools / "tests", ignore=shutil.ignore_patterns("__pycache__"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(SRC.parents[1] / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str) -> subprocess.CompletedProcess | None:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools,
                              env=env, capture_output=True, text=True, timeout=600)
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


def every() -> int:
    missed = 0
    with tempfile.TemporaryDirectory(prefix="mutate-f01510831290-") as tmp:
        tools = _stage(Path(tmp))
        base = _verdict(_run(tools, T[:-1]))
        print("baseline (unmutated copy):", "GREEN" if base == 0 else "NOT GREEN")
        if base != 0:
            return 2
        for name, (rel, old, new, test, pair) in MUTATIONS.items():
            path = tools / rel
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print(f"BROKEN MUTATION   {name}: anchor appears {original.count(old)} times in {rel}")
                missed += 1
                continue
            path.write_text(original.replace(old, new), encoding="utf-8")
            try:
                verdict = _verdict(_run(tools, test))
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                path.write_text(original, encoding="utf-8")
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}")
    print(f"mutations missed: {missed} of {len(MUTATIONS)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    if args.list:
        for name, (_rel, _old, _new, test, pair) in MUTATIONS.items():
            print(f"{name:32} {test.rsplit('.', 2)[-2]}  (pair: {pair.rsplit('.', 2)[-2]})")
        return 0
    if args.all:
        return every()
    parser.error("give --all or --list")


if __name__ == "__main__":
    sys.exit(main())
