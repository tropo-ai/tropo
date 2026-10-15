#!/usr/bin/env python3
"""AC10 of dev-spec f01505ef93d0 (the shipped first-generation path): readers move together.
Written by a Talos T114 sub-builder, 2026-10-09.

UNRUN AT BUILD: Argus ruled that AC10 is not run before Step C. Its FORM was proved (py_compile,
--help, and the GateNegativeFixtures class, which needs no census); the census itself was not run.

usage: python3 -B vault/tools/tests/census_gate_shipped_first_generation.py
           [--tip REV] [--parent REV] [--timeout SECONDS] [unittest arguments]

No argument is required: tip is HEAD of the tree this file sits in, parent is HEAD^, and the gate
calls run_census_f0154b0493ed.census() (that file's machinery, not a new census) with the repo set to
that tree. --tip and --parent exist for the census-sees-red control and for a person. The census JSON
prints whole on stdout before unittest's summary, so a receipt's output digest is the raw evidence.

CensusGate asserts, each in its own test method:
  * each of the eight named suites is among the census's readers and has a row;
  * every row's tip status, and its parent status where the parent ran, is green or RED, never
    EMPTY, TIMEOUT, NO-MATCH or RUNNER-OUTPUT-NOT-JSON (an unmeasured suite is never identical);
  * every RED has a positive measured test count and completed failure collection at BOTH ends, with
    nonempty named failing sets that agree in full; an empty set, a timeout sentinel or incomplete
    collection is unproved even when the outer status says RED and both arrays agree (total test
    counts may differ: passing tests added are not a failure regression);
  * no row differs;
  * the vault index and its SQLite union were in the snapshot the census seeds;
  * check_boot_derivation_fresh reports 0 defects on this tree.
GateNegativeFixtures pins the gate's own reading of a RED row on synthetic rows: the empty-set and
timeout-sentinel collisions are refused, and a completed RED pair is accepted. It runs no census.

The control (acceptance_control_shipped_first_generation.py census-sees-red) prints CONTROL APPLIED,
makes an unreferenced commit object whose principal_for has lost its registry step while the new test
stays, and runs this gate with that commit as --tip and HEAD^ as --parent; test_no_row_differs must fail
naming the suite.

Real run: tropo-verify --with-index --timeout 10800 (the census snapshots the vault index from the tree
it runs in, and takes a suite at up to 2400 seconds).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
TREE = TOOLS.parents[1]

REQUIRED_READERS = ("test_compact_continue_harness_surfaces", "test_docs_site_ship_f015da656468",
                    "test_compact_continue_boot_derivation", "test_boot_single_source_22289459",
                    "test_doc_currency_boot_derivations_one_home", "test_v195_spine_a",
                    "test_boot_view_f01592f200c8", "test_boot_read_report")
MEASURED = ("green", "RED")
UNPROVED = ("EMPTY", "TIMEOUT", "NO-MATCH", "RUNNER-OUTPUT-NOT-JSON")
SNAPSHOT_REQUIRED = ("vault/00-index.jsonl", "vault/00-index.sqlite")
#: A named failure, as the census reads it: unittest's FAIL:/ERROR: headers, pytest's FAILED/ERROR ids.
NAMED_FAILURE = re.compile(r"^(?:FAIL: |ERROR: |FAILED |ERROR )\S")


def census_module():
    spec = importlib.util.spec_from_file_location("census_gate_sfg_run_census", TESTS / "run_census_f0154b0493ed.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def red_end_proved(census, end) -> list:
    """Why one RED end is unproved ([] when it is proved): a positive measured test count, a completed
    direct run (the census's own complete_failure_evidence), and a nonempty set of named failures."""
    why = []
    if end is None:
        return ["the end was not run"]
    if end.get("status") != "RED":
        why.append(f"status {end.get('status')!r}, not RED")
    tests = end.get("tests")
    if not isinstance(tests, int) or tests <= 0:
        why.append(f"no positive measured test count ({tests!r})")
    direct = end.get("direct") or {}
    if direct.get("timed_out") is not False:
        why.append("the direct run timed out or was not made")
    failing = end.get("failing")
    if not isinstance(failing, list) or not failing:
        why.append("an empty failing set")
    elif not all(isinstance(line, str) and NAMED_FAILURE.match(line) for line in failing):
        why.append(f"a failing entry that names no test ({[x for x in failing if not (isinstance(x, str) and NAMED_FAILURE.match(x))][:2]!r})")
    if not why and not census.complete_failure_evidence(end):
        why.append("failure collection incomplete (complete_failure_evidence is false)")
    return why


def red_row_problems(census, row) -> list:
    """Every reason a row RED at the tip does not prove 'red in exactly the same way' at the parent."""
    tip, parent = row.get("tip") or {}, row.get("parent")
    if tip.get("status") != "RED":
        return []
    problems = [f"tip: {w}" for w in red_end_proved(census, tip)]
    problems += [f"parent: {w}" for w in red_end_proved(census, parent)]
    if not problems and census.comparison_failures(tip["failing"]) != census.comparison_failures(parent["failing"]):
        problems.append("the named failing sets do not agree in full")
    return problems


def unmeasured(row) -> list:
    return [(row.get("suite"), end, (row.get(end) or {}).get("status")) for end in ("tip", "parent")
            if row.get(end) is not None and (row.get(end) or {}).get("status") not in MEASURED]


class CensusGate(unittest.TestCase):
    """AC10's assertions over one census of this tree. main() sets TIP, PARENT and TIMEOUT."""

    REPO = TREE
    TIP = "HEAD"
    PARENT = "HEAD^"
    TIMEOUT = 2400
    result = None

    @classmethod
    def setUpClass(cls):
        cls.census = census_module()
        cls.result = cls.census.census(str(cls.REPO), cls.TIP, cls.PARENT, cls.TIMEOUT,
                                       log=lambda line: print(line, file=sys.stderr, flush=True))
        cls.rows = {row["suite"]: row for row in cls.result["suites"]}
        print(json.dumps(cls.result, indent=1, sort_keys=True), flush=True)

    def test_each_named_suite_is_a_reader_with_a_row(self):
        missing = [suite for suite in REQUIRED_READERS if suite not in self.rows]
        self.assertEqual(missing, [], f"named readers without a census row: {missing}")

    def test_every_row_is_measured_at_each_end(self):
        found = [entry for row in self.result["suites"] for entry in unmeasured(row)]
        self.assertEqual(found, [], f"rows not measured green or RED: {found}")

    def test_every_red_is_proved_at_both_ends(self):
        unproved = {row["suite"]: red_row_problems(self.census, row) for row in self.result["suites"]}
        unproved = {suite: why for suite, why in unproved.items() if why}
        self.assertEqual(unproved, {}, f"RED rows whose sameness is unproved: {unproved}")

    def test_no_row_differs(self):
        differs = [row["suite"] for row in self.result["suites"] if row["verdict"] == "differs"]
        self.assertEqual(differs, [], f"census rows that differ: {differs}")

    def test_the_index_and_its_sqlite_union_were_in_the_snapshot(self):
        present = (self.result.get("generated_state") or {}).get("present") or {}
        absent = [rel for rel in SNAPSHOT_REQUIRED if not present.get(rel)]
        self.assertEqual(absent, [], f"not in the census's snapshot: {absent}")

    def test_boot_derivations_are_fresh(self):
        if str(TOOLS) not in sys.path:
            sys.path.insert(0, str(TOOLS))
        spec = importlib.util.spec_from_file_location("census_gate_sfg_validator", TOOLS / "tropo-validate.py")
        validator = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = validator
        spec.loader.exec_module(validator)
        findings, _checked, defects = validator.check_boot_derivation_fresh(TREE)
        self.assertEqual(defects, 0, f"check_boot_derivation_fresh: {findings[:5]}")


class GateNegativeFixtures(unittest.TestCase):
    """The gate's own reading of a RED row, on synthetic rows. No census runs."""

    @classmethod
    def setUpClass(cls):
        cls.census = census_module()

    @staticmethod
    def end(failing, tests=3, timed_out=False, footer=True):
        lines = "".join(f"{line}\n" for line in failing)
        counts = sum(line.startswith("FAIL: ") for line in failing)
        errors = sum(line.startswith("ERROR: ") for line in failing)
        summary = ", ".join(part for part in (f"failures={counts}" if counts else "",
                                              f"errors={errors}" if errors else "") if part) or "failures=1"
        stderr = lines + (f"\nRan {tests} tests in 0.1s\n\nFAILED ({summary})\n" if footer else "")
        return {"status": "RED", "tests": tests, "failing": list(failing),
                "direct": {"harness": "unittest", "returncode": None if timed_out else 1,
                           "timed_out": timed_out, "stdout": "", "stderr": stderr}}

    def row(self, tip, parent):
        return {"suite": "test_fixture", "tip": tip, "parent": parent,
                "verdict": self.census.verdict(tip, parent)}

    def test_a_completed_red_pair_is_accepted(self):
        failing = ["FAIL: test_x (__main__.Fixture)"]
        row = self.row(self.end(failing, tests=3), self.end(failing, tests=2))
        self.assertEqual(red_row_problems(self.census, row), [])
        self.assertEqual(row["verdict"], "identical")

    def test_the_empty_set_collision_is_refused(self):
        row = self.row(self.end([]), self.end([]))
        problems = red_row_problems(self.census, row)
        self.assertTrue(any("empty failing set" in p for p in problems), problems)

    def test_the_timeout_sentinel_collision_is_refused(self):
        sentinel = ["TIMEOUT"]
        row = self.row(self.end(sentinel, timed_out=True, footer=False),
                       self.end(sentinel, timed_out=True, footer=False))
        problems = red_row_problems(self.census, row)
        self.assertTrue(any("timed out" in p for p in problems), problems)
        self.assertTrue(any("names no test" in p for p in problems), problems)

    def test_incomplete_collection_with_agreeing_sets_is_refused(self):
        failing = ["FAIL: test_x (__main__.Fixture)"]
        row = self.row(self.end(failing, footer=False), self.end(failing, footer=False))
        problems = red_row_problems(self.census, row)
        self.assertTrue(any("incomplete" in p for p in problems), problems)

    def test_a_red_with_no_measured_count_is_refused(self):
        failing = ["FAIL: test_x (__main__.Fixture)"]
        tip, parent = self.end(failing), self.end(failing)
        tip["tests"] = parent["tests"] = None
        problems = red_row_problems(self.census, self.row(tip, parent))
        self.assertTrue(any("positive measured test count" in p for p in problems), problems)

    def test_an_unmeasured_status_is_named(self):
        row = {"suite": "test_fixture", "tip": {"status": "TIMEOUT"}, "parent": {"status": "EMPTY"}}
        self.assertEqual(unmeasured(row), [("test_fixture", "tip", "TIMEOUT"), ("test_fixture", "parent", "EMPTY")])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="AC10: the census gate for the shipped first-generation path.")
    parser.add_argument("--tip", default="HEAD", help="for the control and a person (default: HEAD)")
    parser.add_argument("--parent", default="HEAD^", help="for the control and a person (default: HEAD^)")
    parser.add_argument("--timeout", type=int, default=2400, help="seconds per suite (the census default)")
    args, rest = parser.parse_known_args(argv)
    CensusGate.TIP, CensusGate.PARENT, CensusGate.TIMEOUT = args.tip, args.parent, args.timeout
    program = unittest.main(module=__name__, argv=[sys.argv[0], *rest], verbosity=2, exit=False)
    return 0 if program.result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
