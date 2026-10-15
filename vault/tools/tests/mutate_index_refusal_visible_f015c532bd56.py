#!/usr/bin/env python3
"""f015c532bd56: the mutation harness for tests/test_index_refusal_visible_f015c532bd56.py.

Each named mutation puts back one regression in a throwaway copy of vault/tools (with the
tests, vault/capsules and .tropo/scripts), then runs ONE named test METHOD there. The real
tree is never edited; the child environment is stripped of GIT_* and TROPO_*. The shape of
tests/mutate_v1102_c3_f01507b9f314.py, and its exit codes:

    python3 -B vault/tools/tests/mutate_index_refusal_visible_f015c532bd56.py --mutation NAME --test tests.MODULE.CLASS.METHOD
        exit 0: the method passed under the mutation (MISSED); 1: it failed BY ASSERTION
        (caught); 2: anything else (an error, zero tests, an anchor not matching once, or
        an unmutated method that is not green).
    python3 -B vault/tools/tests/mutate_index_refusal_visible_f015c532bd56.py --all [--only NAME ...]
        every mutation: its method and pair green unmutated, then its method red BY
        ASSERTION and its pair still green; exit 0 only then.
    python3 -B vault/tools/tests/mutate_index_refusal_visible_f015c532bd56.py --list
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
ROOT = TOOLS.parents[1]
RI = "tropo-rebuild-index.py"
OBC = "lib/orient_boot_current.py"
PLANTS = "lib/leaked_plants.py"
T2 = "tests.test_index_refusal_visible_f015c532bd56.TheSnapshotReadsOnlyWhatItCompares."
T5 = "tests.test_orient_adoption.TheUnindexedSourceDiagnosticNamesItsSubject."
T1 = "tests.test_index_refusal_visible_f015c532bd56.TheRebuildIndexesWhatItMissedAndSaysSoLast."
T4 = "tests.test_index_refusal_visible_f015c532bd56.EveryRefusalNamesItsCode."
TL = "tests.test_index_refusal_visible_f015c532bd56.TheReasonReachesTheLog."
LOG, RUN, DRAIN = "lib/tool_log.py", "lib/tool_run.py", "tropo-drain-tool-telemetry.py"

# name -> ([(file under vault/tools, anchor, replacement), ...], the method it turns red, its pair)
MUTATIONS: dict = {
    # ---- item 1: a refused or late full --apply indexes what it missed, and says so last ----
    "refused-run-skips-the-missing-pass": ([(RI,   # only a rebuild that succeeded looks
        "    if args.apply:\n        # f015c532bd56 item 1:",
        "    if args.apply and rebuild_rc == 0:\n        # f015c532bd56 item 1:")],
        T1 + "test_a_refused_rebuild_still_indexes_the_missing_source_and_keeps_its_exit",
        T1 + "test_a_late_source_is_indexed_after_an_ok_rebuild"),
    "missing-pass-overrides-the-exit": ([(RI,   # indexing something turns a refusal into 0
        "        print(_result_line(rebuild_rc, rc, missing), flush=True)\n    return rc\n",
        "        print(_result_line(rebuild_rc, rc, missing), flush=True)\n"
        "        return 0 if missing['indexed'] else rc\n    return rc\n")],
        T1 + "test_a_refused_rebuild_still_indexes_the_missing_source_and_keeps_its_exit",
        T1 + "test_a_late_source_is_indexed_after_an_ok_rebuild"),
    "result-line-not-last-on-stdout": ([(RI,   # the invisible refusal again: RESULT on stderr
        "        print(_result_line(rebuild_rc, rc, missing), flush=True)\n",
        "        print(_result_line(rebuild_rc, rc, missing), file=sys.stderr, flush=True)\n")],
        T1 + "test_a_refused_rebuild_still_indexes_the_missing_source_and_keeps_its_exit",
        T1 + "test_the_finder_is_uid_exact_over_both_indexes"),
    "finder-reads-the-current-index-only": ([(RI,   # argus-a195's first count, 2,234 "missing"
        "    for name in ('00-index.jsonl', '00-archive-index.jsonl'):\n        path = vault_root / 'vault' / name\n",
        "    for name in ('00-index.jsonl',):\n        path = vault_root / 'vault' / name\n")],
        T1 + "test_the_finder_is_uid_exact_over_both_indexes",
        T1 + "test_a_refused_rebuild_still_indexes_the_missing_source_and_keeps_its_exit"),
    "missing-pass-indexes-plants": ([(RI,   # item 5's rule not read by item 1's writer
        "        if leaked_plants.is_leaked_plant(vault_root, relative, frontmatter):\n",
        "        if False:\n")],
        T1 + "test_a_leaked_test_plant_is_declined_never_indexed",
        T1 + "test_a_refused_rebuild_still_indexes_the_missing_source_and_keeps_its_exit"),
    # ---- item 4: one enumeration of refusal reasons, in RESULT and on the log's end line ----
    "refusal-site-without-code": ([(RI,   # a refusal returns without naming why
        "        _refused('partition-invalid', 'ADR-047 index partition lost records')\n", "")],
        T4 + "test_every_non_zero_return_is_preceded_by_a_code",
        T4 + "test_the_snapshot_blockers_message_is_the_one_the_classifier_reads"),
    "other-becomes-the-default": ([   # two named sites fall back to 'other'
        (RI, "        _refused('partition-invalid', 'ADR-047 index partition lost records')\n",
             "        _refused('other', 'ADR-047 index partition lost records')\n"),
        (RI, "        _refused('sqlite-failed', 'SQLite index preparation returned no durable image')\n",
             "        _refused('other', 'SQLite index preparation returned no durable image')\n")],
        T4 + "test_other_is_a_fallback_at_few_sites_and_every_code_is_declared",
        T4 + "test_every_non_zero_return_is_preceded_by_a_code"),
    "classifier-misses-blockers": ([(RI,   # every snapshot failure read as a failed read
        "            if str(reason).startswith('exact derivation manifest is incomplete')\n",
        "            if False\n")],
        T4 + "test_the_snapshot_blockers_message_is_the_one_the_classifier_reads",
        T4 + "test_every_non_zero_return_is_preceded_by_a_code"),
    "result-drops-the-code": ([(RI,   # RESULT says REFUSED and not why
        "        head = (f'full rebuild REFUSED ({_REFUSAL.get(\"code\") or \"other\"}): {first} '\n",
        "        head = (f'full rebuild REFUSED: {first} '\n")],
        T1 + "test_a_real_refusal_names_its_code_in_result_the_log_and_the_report",
        T1 + "test_a_late_source_is_indexed_after_an_ok_rebuild"),
    "reason-never-reaches-the-log": ([(RI,   # the operator sees the code, the log does not
        "            tool_run.set_reason(_REFUSAL.get('code') or 'other')\n", "            pass\n")],
        T1 + "test_a_real_refusal_names_its_code_in_result_the_log_and_the_report",
        T1 + "test_a_late_source_is_indexed_after_an_ok_rebuild"),
    "reader-rejects-reason": ([(LOG,   # the key left out of the end line's declared set
        '    "end": (frozenset({"k", "v", "i", "out", "exit", "ms", "at"}), frozenset({"reason"})),\n',
        '    "end": (frozenset({"k", "v", "i", "out", "exit", "ms", "at"}), frozenset()),\n')],
        TL + "test_a_reason_is_written_and_read_back",
        TL + "test_an_end_line_without_a_reason_is_still_legal"),
    "bad-reason-costs-the-line": ([(LOG,   # a reason outside its shape written anyway
        '    if reason is not None and _SHAPES["reason"](reason):\n',
        "    if reason is not None:\n")],
        TL + "test_a_reason_outside_its_shape_leaves_the_end_line_standing",
        TL + "test_a_reason_is_written_and_read_back"),
    "reason-inherited-by-the-next-call": ([(RUN,   # _begin does not clear the last reason
        "    _REASON.clear()\n    call = os.urandom(16).hex()\n", "    call = os.urandom(16).hex()\n")],
        TL + "test_the_next_call_does_not_inherit_a_reason",
        TL + "test_a_reason_is_written_and_read_back"),
    "report-ignores-reason": ([(DRAIN,   # the one renderer never reads the key
        '            "reason": end.get("reason") if end else None,\n', '            "reason": None,\n')],
        T1 + "test_a_real_refusal_names_its_code_in_result_the_log_and_the_report",
        T1 + "test_a_late_source_is_indexed_after_an_ok_rebuild"),
    # ---- item 2: the snapshot reads only what it compares, and records the same ----------
    "plan-drops-symlink-target": ([(RI,   # a compared blob left out of the plan
        "            target_head = head_inventory.get(target)\n"
        "            if target_head is not None:\n"
        "                oids.add(target_head[1])\n",
        "            pass\n")],
        T2 + "test_one_read_of_exactly_the_compared_blobs",
        T2 + "test_what_it_records_is_what_reading_everything_recorded"),
    "plan-reads-all-head": ([(RI,   # the read before item 2: every blob in HEAD
        "        _compared_head_oids(vault_root, inputs, head_inventory),\n",
        "        {oid for _mode, oid in head_inventory.values()},\n")],
        T2 + "test_one_read_of_exactly_the_compared_blobs",
        T2 + "test_what_it_records_is_what_reading_everything_recorded"),
    "late-read-dropped": ([(RI,   # a blob the plan missed is taken as missing
        "        if oid not in committed_blobs:\n"
        "            extra, _extra_reason = _read_git_blob_batch(vault_root, {oid})\n"
        "            committed_blobs.update(extra or {})\n",
        "        pass\n")],
        T2 + "test_a_blob_the_plan_missed_is_read_late_never_taken_as_missing",
        T2 + "test_one_read_of_exactly_the_compared_blobs"),
    # ---- item 5: the boot packet's diagnostic, one pass, and a leaked test plant ------------
    "first-offender-only": ([(OBC,   # the raise before item 5: one file named per boot
        "                unindexed.append((relative, fm, audience))\n",
        "                raise ValueError(_unindexed_message(root, [(relative, fm, audience)], len(known_paths)))\n")],
        T5 + "test_every_unindexed_owned_source_is_named_in_one_pass",
        T5 + "test_the_message_names_the_measured_cure_for_that_record"),
    "plant-given-the-index-cure": ([(OBC,   # a leaked plant told to index itself
        "        if leaked_plants.is_leaked_plant(root, relative, fm):\n", "        if False:\n")],
        T5 + "test_a_leaked_test_plant_is_named_a_plant_and_never_given_the_index_cure",
        T5 + "test_every_unindexed_owned_source_is_named_in_one_pass"),
    "plant-without-asking-git": ([(PLANTS,   # tagged is enough: a TRACKED fixture called a plant
        "    return untracked(Path(root), relative)\n", "    return True\n")],
        T5 + "test_a_tracked_or_untagged_source_keeps_the_index_cure",
        T5 + "test_a_leaked_test_plant_is_named_a_plant_and_never_given_the_index_cure"),
    "tags-read-as-text": ([(PLANTS,   # the reader's inline list read as one word, as first built
        "    if not isinstance(tags, (list, tuple)):\n",
        "    if not isinstance(tags, (list, tuple)):\n        tags = str(tags or '').split()\n    if False:\n")],
        T5 + "test_a_leaked_test_plant_is_named_a_plant_and_never_given_the_index_cure",
        T5 + "test_every_unindexed_owned_source_is_named_in_one_pass"),
}


def _stage(work: Path) -> Path:
    studio = work / "studio"
    tools = studio / "vault" / "tools"
    shutil.copytree(TOOLS, tools, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    if not (tools / "tests" / "__init__.py").exists():
        (tools / "tests" / "__init__.py").write_text("", encoding="utf-8")
    shutil.copytree(TOOLS.parent / "capsules", tools.parent / "capsules",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / ".tropo" / "scripts", studio / ".tropo" / "scripts",
                    ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    (studio / "STUDIO.md").write_text("# mutation fixture\n", encoding="utf-8")
    return tools


def _run(tools: Path, test: str):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))}
    try:
        return subprocess.run([sys.executable, "-B", "-m", "unittest", test], cwd=tools, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return None


def _verdict(done) -> int:
    """0 passed, 1 failed BY ASSERTION, 2 anything else (an error, a timeout, zero tests)."""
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


def _apply(tools: Path, name: str):
    originals: dict = {}
    for rel, old, new in MUTATIONS[name][0]:
        path = tools / rel
        text = path.read_text(encoding="utf-8")
        originals.setdefault(path, text)
        if text.count(old) != 1:
            _restore(originals)
            return {}, f"an anchor of {name!r} appears {text.count(old)} times in {rel}, not once"
        path.write_text(text.replace(old, new), encoding="utf-8")
    return originals, None


def _restore(originals: dict) -> None:
    for path, text in originals.items():
        path.write_text(text, encoding="utf-8")


def one(name: str, test: str) -> int:
    if name not in MUTATIONS:
        print(f"CONTROL REFUSED: unknown mutation {name!r}; known: {', '.join(MUTATIONS)}")
        return 2
    with tempfile.TemporaryDirectory(prefix="mutate-f015c532bd56-") as tmp:
        tools = _stage(Path(tmp))
        if _verdict(_run(tools, test)) != 0:
            print(f"CONTROL REFUSED: the unmutated {test} is not green, so a red would prove nothing")
            return 2
        _originals, broken = _apply(tools, name)
        if broken:
            print(f"CONTROL DID NOT APPLY: {broken}")
            return 2
        print(f"CONTROL APPLIED: {name}")
        done = _run(tools, test)
        verdict = _verdict(done)
    if done is not None:
        print("\n".join(l for l in done.stderr.splitlines() if l.startswith(("Ran ", "OK", "FAILED (", "AssertionError"))))
    print(f"{name} -> {test.rsplit('.', 1)[-1]}: " + ("passed (MISSED)", "FAILED by assertion (caught)", "ERROR")[verdict])
    return verdict


def every(names=None) -> int:
    names = list(names or MUTATIONS)
    missed, baselines = 0, {}
    with tempfile.TemporaryDirectory(prefix="mutate-f015c532bd56-") as tmp:
        tools = _stage(Path(tmp))
        for name in names:
            edits, test, pair = MUTATIONS[name]
            for method in (test, pair):
                if method not in baselines:
                    baselines[method] = _verdict(_run(tools, method))
            if baselines[test] != 0 or baselines[pair] != 0:
                print(f"UNMUTATED NOT GREEN  {name}")
                missed += 1
                continue
            originals, broken = _apply(tools, name)
            if broken:
                print(f"BROKEN MUTATION   {broken}")
                missed += 1
                continue
            try:
                done = _run(tools, test)
                verdict = _verdict(done)
                pair_verdict = _verdict(_run(tools, pair))
            finally:
                _restore(originals)
            caught = verdict == 1 and pair_verdict == 0
            missed += not caught
            label = ("RED (caught)" if caught else "PAIR NOT GREEN" if verdict == 1
                     else "GREEN (MISSED)" if verdict == 0 else "RED BY ERROR")
            print(f"{label:15} {name}  ->  {test.rsplit('.', 1)[-1]}  (pair {pair.rsplit('.', 1)[-1]})", flush=True)
            if verdict == 2 and done is not None:
                print(done.stderr[-1500:])
    print(f"mutations missed: {missed} of {len(names)}")
    return 1 if missed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mutation")
    parser.add_argument("--test")
    args = parser.parse_args()
    if args.list:
        for name, (_edits, test, _pair) in MUTATIONS.items():
            print(f"{name:36} {test.rsplit('.', 1)[-1]}")
        print(f"{len(MUTATIONS)} mutations")
        return 0
    if args.all:
        return every(args.only)
    if args.mutation and args.test:
        return one(args.mutation, args.test)
    parser.error("give --all, --list, or --mutation NAME --test tests.MODULE.CLASS.METHOD")


if __name__ == "__main__":
    sys.exit(main())
