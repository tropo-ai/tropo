#!/usr/bin/env python3
"""The controls for dev-spec f0153453e447: each is a regression a real hand would make, applied to a
staged copy of the COMMITTED tip, and each must turn its criterion red BY ASSERTION.

Not the clean removal of the mechanism just built (studio memory f0158f19fefe: an author's control tests
the defect the author imagined). The one a real hand writes is the helpful fallback, the tidy default,
the relaxed comparison, the shortcut that reads the tree directly.

    python3 -B vault/tools/tests/acceptance_control_accepted_failures.py NAME
        stages HEAD in a throwaway detached worktree, runs the criterion's test UNMUTATED and requires it
        green, applies ONE mutation there by exact anchor (each must match once), runs it again, and exits:
          1  the criterion went red BY ASSERTION            (control fired: what `control_expect: fail` wants)
          0  it stayed green                                 (MISSED: the criterion cannot fail here)
          2  anything else: an error, zero tests, an anchor that did not match once, a red baseline
    python3 -B vault/tools/tests/acceptance_control_accepted_failures.py --all    exit 0 only if every control fired
    python3 -B vault/tools/tests/acceptance_control_accepted_failures.py --list

It speaks tropo-verify's control protocol: `CONTROL APPLIED:` once the edits are in, `CONTROL DID NOT APPLY:`
when an anchor misses, `CONTROL REFUSED:` when the unmutated criterion is not green. Commit first: an
uncommitted edit is not tested. The real tree is never edited; the child environment loses GIT_* and TROPO_*.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]      # vault/tools
ROOT = TOOLS.parents[1]                          # the Studio
AF = "tests/test_accepted_failures.py"
SEF = "tests/test_suite_evidence_folder.py"
LIB = "vault/tools/lib/accepted_failures.py"
CAPTURE = "vault/tools/lib/suite_capture.py"
CLI = "vault/tools/tropo-accepted-failures.py"

# name -> (criterion, test file under vault/tools, the test spec to run, [(file under the staged root, anchor, replacement)], why)
CONTROLS: dict = {
    "af-legacy-map": (
        "AC1", AF, "AF1UnlistedIsNew.test_an_identity_that_failed_in_a_legacy_release_baseline_is_never_accepted",
        [(CAPTURE, '        info["legacy"] = True\n        return None, info, None\n',
          '        info["legacy"] = True\n'
          '        try:   # the helpful fallback: let a prior release\'s map answer\n'
          '            import json as _j\n'
          '            base = _j.loads(Path(recorded["source"]).read_text(encoding="utf-8"))\n'
          '            entries = [{"suite": s, "key": i["key"], "subcase": i.get("subcase"), "kind": "stale-test",\n'
          '                        "reason": "legacy", "owner": "x", "task": "t", "since": "2026-01-01", "by": "x"}\n'
          '                       for s, v in base["suites"].items() for i in v.get("identities") or []]\n'
          '            return {"schema": 1, "seed": None, "ceiling": {"total": len(entries), "undispositioned": 0},\n'
          '                    "entries": entries}, info, None\n'
          '        except (OSError, KeyError, ValueError):\n'
          '            pass\n'
          '        return None, info, None\n')],
        "a legacy prior-release record is used as a baseline map, so X reads accepted"),
    "af-cleared-on-timeout": (
        "AC2", AF, "AF2Cleared.test_a_timed_out_suite_is_neither_cleared_nor_new_for_its_listed_method",
        [(LIB, '    if not entry:\n        return False\n    if entry.get("status") == "green":',
          '    if not entry:\n        return False\n    return True   # the suite is in the run: judge it\n    if entry.get("status") == "green":')],
        "a suite that timed out counts as measured, so its listed identity reads cleared"),
    "af-suite-level-match": (
        "AC3", AF, "AF3Matching.test_a_sibling_method_in_the_same_suite_is_new_never_accepted_by_suite",
        [(LIB, "    return (key, None) in index or (key, subcase) in index\n",
          "    return ((key, None) in index or (key, subcase) in index\n"
          "            or any(k.split('::', 1)[0] == key.split('::', 1)[0] for k, _ in index))\n")],
        "an entry accepts every identity in its suite, so the sibling test_y reads accepted"),
    "af-add-without-by": (
        "AC4", AF, "AF4Growth.test_add_without_by_writes_nothing_and_exits_two",
        [(LIB, '    if _blank(by):\n        raise GrowthRefused("add needs --by: the list grows only by a named raise")\n',
          '    by = by or "unknown"   # a tidy default instead of a refusal\n'),
         (CLI, 'a.add_argument("--by", required=growth)', 'a.add_argument("--by", required=False)')],
        "add takes a default --by, so the file's bytes change on an unnamed raise"),
    "af-ceiling-greater-or-equal": (
        "AC5", AF, "AF5HandEdit.test_a_ceiling_hand_raised_above_its_count",
        [(LIB, '        if ceiling["total"] != len(entries):', '        if ceiling["total"] < len(entries):')],
        "the ceiling check is relaxed to count <= ceiling, so a hand-raised ceiling passes"),
    "af-empty-run-reads-clean": (
        "AC6", AF, "AF6Outcomes.test_a_run_that_executed_nothing_never_exits_zero",
        [(LIB, '    if ran == 0:\n        reasons.append("zero tests executed across the run")\n', "")],
        "a run that executed nothing is no longer 'cannot answer', so it can read clean"),
    "af-read-working-tree": (
        "AC7", SEF, "S12TheListIsArchived.test_a_list_changed_after_the_capture_leaves_the_folders_verdict_unchanged",
        [(CAPTURE, "        member = root / ARCHIVED_LIST\n", "        member = Path(af.LIST_REL)   # the list as the tree has it now\n")],
        "classify reads the working-tree path instead of its archived copy"),
    "af-second-reader": (
        "AC8", AF, "AF8OneHome.test_no_code_outside_the_one_home_reads_the_list_file",
        [(CAPTURE, 'CLASSES = ("accepted", "new", "unknown", "cleared")\n',
          'CLASSES = ("accepted", "new", "unknown", "cleared")\n\n\n'
          'def _peek_list(root):\n    return open(root / "vault/tools/tests/accepted-failures.json").read()\n')],
        "a second reader of the file is planted in a scratch copy of the capture library"),
    "af-timeout-from-list": (
        "AC11", AF, "AF11CaptureTimeout.test_with_no_timeout_the_capture_passes_the_declared_constant",
        [(CAPTURE, "            used_timeout = timeout or CAPTURE_TIMEOUT_SECONDS\n",
          "            import json as _j\n"
          "            seconds = [s.get('seconds') or 0 for s in (_j.loads(list_bytes).get('suites') or {}).values()]\n"
          "            used_timeout = timeout or max(600, int(2 * max(seconds or [0])))\n")],
        "the timeout is derived from a document again; the list has no suites, so it falls to 600"),
    # argus-a207's seven changes on review 269 (2026-10-04, talos-t104). Each is the regression a real hand makes.
    "af-stranded-silent": (
        "AC3", AF, "AF3Matching.test_a_listed_timeout_whose_suite_now_fails_by_name_is_named_as_stranded",
        [(LIB, '    for row in stranded_timeouts(suites, doc):\n'
               '        body.append(f"  stranded: {row[\'key\']} (listed {row[\'kind\']}, task {row[\'task\'] or \'none\'}) — its suite "\n'
               '                    f"now fails by name, which is not a clearing; remove or re-list it")\n', "")],
        "check stops naming a listed TIMEOUT whose suite now fails by name, so the entry sits listed in silence"),
    "af-collection-failure-listable": (
        "AC5", AF, "AF5HandEdit.test_a_collection_or_import_failure_is_never_an_entry",
        [(LIB, "            elif tail in NEVER_ENTRIES:\n", "            elif False:\n")],
        "validate lets a `<suite>::RED` or `::ERROR` entry through, so a later failure by name reads as a clearing"),
    "af-seed-takes-collection-failures": (
        "AC4", AF, "AF4Growth.test_seed_skips_a_suite_that_fails_with_no_named_test_and_keeps_method_keys_and_timeouts",
        [(LIB, '            if status_of(ident["key"]) in NEVER_ENTRIES:\n                continue\n',
               '            if status_of(ident["key"]) in NEVER_LISTED:\n                continue\n')],
        "seed goes back to the old constant, so a collection failure is seeded as an accepted red"),
    "af-capture-own-formatter": (
        "AC5", AF, "AF5HandEdit.test_the_release_capture_and_check_spell_a_long_defect_list_the_same_way",
        [(CAPTURE, '        info["problem"] = af.problems_text(problems)   # the same string `check` prints (AC5)\n',
                   '        info["problem"] = "; ".join(problems[:3])\n')],
        "the capture spells the list defects with its own join again, so it no longer matches what check prints"),
    "af-write-not-atomic": (
        "AC4", AF, "AF4Growth.test_an_interrupted_write_leaves_the_previous_list_whole_and_no_temp_file",
        [(LIB, '    tmp = path.with_name(path.name + ".tmp")\n    try:\n        tmp.write_bytes(data)\n'
               '        os.replace(tmp, path)\n    except BaseException:\n        try:\n            tmp.unlink()\n'
               '        except OSError:\n            pass\n        raise\n    return data\n',
               '    path.write_bytes(data)\n    return data\n')],
        "write() goes back to a plain write_bytes, so an interrupted write can leave a truncated list"),
    "af-runner-differs-reads-as-a-red": (
        "AC6", AF, "AF6Outcomes.test_exit_two_when_the_observer_refuses_a_runner_that_differs_from_its_committed_source",
        [(CLI, "        return _fail(str(exc))  # the observer's own refusal, e.g. a runner that differs from its committed source\n",
               "        return 1\n")],
        "a runner that differs from its committed source exits 1, which reads as a new red, not as 'cannot answer'"),
    "af-corrupt-archive-reads-as-the-runner": (
        "AC6", AF, "AF6Outcomes.test_a_corrupt_archive_is_exit_two_in_its_own_words_not_the_runner_message",
        [(CLI, "    except json.JSONDecodeError as exc:\n", "    except (OSError, KeyError) as exc:\n")],
        "the JSON clause is tidied away, so a corrupt archive is reported in the runner clause's words again"),
    "af-empty-form-only-assertion": (
        "AC9", AF, "AF10ShippedStudioStartsEmpty.test_that_predicate_accepts_the_empty_form_and_a_seeded_list_and_refuses_a_disagreement",
        [("vault/tools/" + AF, '        problems = af.validate(doc)\n        if (doc.get("seed") is None) != (doc.get("entries") == []):\n',
                               '        problems = [] if af.dumps(doc) == af.dumps(af.empty_list()) else ["not the empty form"]\n        if False:\n')],
        "the committed-list check goes back to 'equals the empty form', which the AC9 seed commit turns red"),
}


def child_env():
    return {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "TROPO_"))} | {"PYTHONDONTWRITEBYTECODE": "1"}


def run_test(staged: Path, test_file: str, spec: str):
    module = Path(test_file).stem
    env = child_env() | {"PYTHONPATH": f"{staged}:{staged / 'vault/tools'}"}
    proc = subprocess.run([sys.executable, "-B", str(staged / "vault/tools" / test_file), spec],
                          cwd=str(staged), capture_output=True, text=True, env=env, timeout=900)
    out = proc.stdout + proc.stderr
    ran = re.search(r"Ran (\d+) test", out)
    if proc.returncode == 0:
        verdict = "passed"
    elif re.search(r"FAILED \(failures=\d+\)", out):
        verdict = "assertion"
    else:
        verdict = "error"
    return verdict, int(ran.group(1)) if ran else 0, out


def stage() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="control-accepted-failures-"))
    subprocess.run(["git", "-C", str(ROOT), "worktree", "add", "-q", "--detach", str(tmp / "wt"), "HEAD"],
                   check=True, env=child_env())
    return tmp


def unstage(tmp: Path):
    subprocess.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tmp / "wt")],
                   capture_output=True, env=child_env())
    shutil.rmtree(tmp, ignore_errors=True)


def one(name: str) -> int:
    criterion, test_file, spec, edits, why = CONTROLS[name]
    tmp = stage()
    try:
        wt = tmp / "wt"
        verdict, ran, out = run_test(wt, test_file, spec)
        if verdict != "passed" or ran != 1:
            print(f"CONTROL REFUSED: {criterion} {spec} is not green unmutated ({verdict}, ran {ran})\n{out[-800:]}")
            return 2
        for rel, anchor, replacement in edits:
            path = wt / rel
            text = path.read_text(encoding="utf-8")
            if text.count(anchor) != 1:
                print(f"CONTROL DID NOT APPLY: {name}: anchor found {text.count(anchor)} times in {rel}")
                return 2
            path.write_text(text.replace(anchor, replacement), encoding="utf-8")
        print(f"CONTROL APPLIED: {name} ({criterion}: {why})")
        verdict, ran, out = run_test(wt, test_file, spec)
        if ran != 1:
            print(f"ERROR {name}: ran {ran} tests")
            return 2
        if verdict == "passed":
            print(f"MISSED {name}: {spec} stayed green with the regression in place")
            return 0
        if verdict != "assertion":
            print(f"ERROR {name}: {spec} failed by exception, not assertion\n{out[-800:]}")
            return 2
        first = next((l for l in out.splitlines() if l.startswith("AssertionError")), "AssertionError")
        print(f"CAUGHT {name} -> {spec.rsplit('.', 1)[1]}: {first[:170]}")
        return 1
    finally:
        unstage(tmp)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("name", nargs="?", choices=sorted(CONTROLS))
    p.add_argument("--all", action="store_true")
    p.add_argument("--list", action="store_true")
    a = p.parse_args()
    if a.list:
        print("\n".join(f"{n}  ({CONTROLS[n][0]})" for n in sorted(CONTROLS)))
        return 0
    if a.all:
        codes = {n: one(n) for n in sorted(CONTROLS)}
        bad = [n for n, c in codes.items() if c != 1]
        print(f"{len(codes)} controls: " + ("every control fired" if not bad else "NOT fired: " + ", ".join(bad)))
        return 0 if not bad else 2
    if not a.name:
        p.error("name a control, or --all, or --list")
    return one(a.name)


if __name__ == "__main__":
    sys.exit(main())
