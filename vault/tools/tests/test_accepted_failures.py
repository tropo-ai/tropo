#!/usr/bin/env python3
"""One accepted-failures list — acceptance suite for locked dev-spec f0153453e447.

One class per criterion under the names the criteria's verify commands give (AF1UnlistedIsNew,
AF2Cleared, AF3Matching, AF4Growth, AF5HandEdit, AF6Outcomes, AF8OneHome, AF11CaptureTimeout).
AC7 (the archived copy) lives in test_suite_evidence_folder.py; AC9 and AC10 are peer-reviewed on the
real tree and a real box.

Nothing here runs the real suite population. Fixtures are surrogate derived runs, surrogate lists in
throwaway folders, and one small observed archive written through the same helper the evidence suite
uses. The controls beside this file (acceptance_control_accepted_failures.py) turn each criterion red
by assertion with the regression a real hand would make.

    PYTHONPATH=.:vault/tools python3 -B vault/tools/tests/test_accepted_failures.py AF1UnlistedIsNew -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent
STUDIO = TOOLS.parents[1]
for _p in (str(TOOLS), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from lib import accepted_failures as af  # noqa: E402
from lib import suite_capture as sc  # noqa: E402
import test_suite_evidence_folder as sef  # noqa: E402  (its observed-archive helper and unittest_fail)

CLI = TOOLS / "tropo-accepted-failures.py"

#: What the module found in the environment, put back after it (f015f43f4fcc).
_INHERITED_MARKER: list = []


def setUpModule():
    """f015f43f4fcc: a release capture runs every suite with its own TROPO_SUITE_CAPTURE_ACTIVE
    set. Inherited here, it made every in-process capture() write SKIPPED instead of reaching the
    runner AF11 watches, so both AF11 checks errored with KeyError: 'options' in every capture
    since AF11 landed. The production guard is right; this suite never meant to inherit it. The
    same cure test_suite_evidence_folder.py has had since v1.101 (f0153feaae2c)."""
    _INHERITED_MARKER.append(os.environ.pop(sc.NESTED_ENV, None))


def tearDownModule():
    inherited = _INHERITED_MARKER.pop() if _INHERITED_MARKER else None
    if inherited is not None:
        os.environ[sc.NESTED_ENV] = inherited


# ---------------------------------------------------------------------------
# Surrogates
# ---------------------------------------------------------------------------

def suite(status="green", tests=3, identities=(), executed=None) -> dict:
    """One suite as suite_capture.derive() shapes it. `identities`: (key, subcase[, detail]) rows."""
    rows = [{"key": i[0], "subcase": i[1], "detail": i[2] if len(i) > 2 else f"detail of {i[0]}"} for i in identities]
    return {"status": status, "tests": tests, "reported": None, "skipped": None, "executed": executed,
            "failed": None, "errors": None, "seconds": 1.0, "identities": rows}


def red(*identities, tests=4) -> dict:
    return suite("RED", tests, identities)


def derived(**suites) -> dict:
    """A derived run. Keyword names use `_` for `.`: test_a_py -> test_a.py."""
    return {"suites": {name.replace("_py", ".py"): value for name, value in suites.items()},
            "skips": [], "environmental_skips": [], "deferred": [],
            "observer_complete": True, "observer_errors": []}


def entry(key, kind="stale-test", subcase=None, **over) -> dict:
    row = {"suite": key.split("::", 1)[0], "key": key, "subcase": subcase, "kind": kind,
           "reason": f"why {key} is red", "owner": "talos", "task": "f015aaaaaaaa",
           "since": "2026-10-01", "by": "talos-t102"}
    if kind == af.UNDISPOSITIONED:
        row["task"] = None
    row.update(over)
    return row


def listing(*entries) -> dict:
    doc = af.empty_list()
    doc["entries"] = list(entries)
    doc["ceiling"] = {"total": len(entries),
                      "undispositioned": sum(1 for e in entries if e["kind"] == af.UNDISPOSITIONED)}
    return doc


X = "test_a.py::K.test_x"
Y = "test_a.py::K.test_y"


class _Tmp(sef._Evidence):
    """The evidence suite's fixture base (a temp folder, `folder()`, `baseline()`, `listing()`, `classify()`)
    plus this suite's list-file, CLI and observed-archive helpers."""

    def list_file(self, doc=None, *, raw: bytes = None, name="list.json") -> Path:
        path = self.tmp / name
        path.write_bytes(raw if raw is not None else af.dumps(doc if doc is not None else af.empty_list()))
        return path

    def cli(self, list_path, *args):
        proc = subprocess.run([sys.executable, "-B", str(CLI), "--list", str(list_path), *args],
                              capture_output=True, text=True, timeout=120, cwd=str(self.tmp))
        return proc

    def observed(self, suites, name=None) -> Path:
        self._observed_count = getattr(self, "_observed_count", 0) + 1
        return sef.make_observed(self.tmp / (name or f"observed-{self._observed_count}"), suites)


def outcome(run, doc):
    return af.outcome(run, doc, af.sha12(af.dumps(doc)))


# ---------------------------------------------------------------------------
# AC1 — an unlisted red is new, whatever main or the last release did
# ---------------------------------------------------------------------------

class AF1UnlistedIsNew(_Tmp):
    def test_an_unlisted_identity_is_new_and_the_verdict_is_one(self):
        result = outcome(derived(test_a_py=red((X, None))), af.empty_list())
        self.assertEqual(result["exit"], 1)
        self.assertIn(f"  new: {X}", result["lines"])

    def test_the_same_run_with_it_listed_is_accepted_and_the_verdict_is_zero(self):
        result = outcome(derived(test_a_py=red((X, None)), test_b_py=suite()), listing(entry(X)))
        self.assertEqual(result["exit"], 0)
        self.assertTrue(any(line.startswith(f"  accepted: {X}") for line in result["lines"]), result["lines"])
        self.assertFalse(any(line.startswith("  new:") for line in result["lines"]))

    def _red_folder(self, **kw):
        red_suite = {"status": "RED", "tests": 1,
                     "attempts": [("script", 1, "", sef.unittest_fail("test_x (__main__.K)"))]}
        return self.folder({"test_a.py": red_suite}, **kw)

    def test_the_release_classifier_reads_an_unlisted_red_as_new(self):
        result = self.classify(self._red_folder(listed=af.empty_list()))
        self.assertEqual((result.classes["new"], result.classes["accepted"]), ([X], []))
        self.assertTrue(result.needs_reason)

    def test_an_identity_that_failed_in_a_legacy_release_baseline_is_never_accepted(self):
        """Main and the last release do not make a red acceptable. A folder holding a prior-release
        baseline record in which X failed reads X unknown, never accepted; a folder with the archived
        list empty reads X new. The old `pre-existing` class is gone."""
        legacy = self.baseline({"test_a.py": {"status": "RED", "tests": 1, "identities": [
            {"key": X, "subcase": None}]}})
        old_shape = self.classify(self._red_folder(baseline=legacy, name="old-shape"))
        self.assertEqual((old_shape.classes["accepted"], old_shape.classes["new"]), ([], []))
        self.assertEqual(old_shape.classes["unknown"], [X])
        self.assertNotIn("pre_existing", old_shape.classes)
        new_shape = self.classify(self._red_folder(listed=af.empty_list(), name="new-shape"))
        self.assertEqual(new_shape.classes["new"], [X])

    def test_the_header_names_the_list_and_every_count(self):
        result = outcome(derived(test_a_py=red((X, None), (Y, None))), listing(entry(X)))
        head = result["lines"][0]
        self.assertIn(af.sha12(af.dumps(listing(entry(X)))), head)
        self.assertIn("(1 entries, 0 undispositioned)", head)
        self.assertIn("1 suites ran", head)
        self.assertIn("1 accepted, 1 new, 0 cleared", head)


# ---------------------------------------------------------------------------
# AC2 — cleared only on a measured result
# ---------------------------------------------------------------------------

class AF2Cleared(_Tmp):
    def _cleared(self, run, doc):
        return [row["label"] for row in af.reconcile(run["suites"], doc)["cleared"]]

    def test_a_green_suite_with_tests_executed_clears_its_listed_identity(self):
        self.assertEqual(self._cleared(derived(test_a_py=suite(tests=4)), listing(entry(X))), [X])

    def test_a_red_suite_that_names_other_failures_clears_an_identity_that_no_longer_fails(self):
        self.assertEqual(self._cleared(derived(test_a_py=red((Y, None))), listing(entry(X))), [X])

    def test_a_suite_that_did_not_run_is_neither_cleared_nor_new(self):
        run = derived(test_b_py=suite())   # a --filter run: test_a.py is not in it
        got = af.reconcile(run["suites"], listing(entry(X)))
        self.assertEqual((got["cleared"], got["new"], got["accepted"]), ([], [], []))

    def test_a_timed_out_suite_is_neither_cleared_nor_new_for_its_listed_method(self):
        run = derived(test_a_py=suite("TIMEOUT", 0, [("test_a.py::TIMEOUT", None, "timed out")]))
        got = af.reconcile(run["suites"], listing(entry(X)))
        self.assertEqual(got["cleared"], [])
        self.assertEqual([r["label"] for r in got["new"]], ["test_a.py::TIMEOUT"])

    def test_an_empty_suite_is_neither_cleared_nor_listed_and_is_named(self):
        run = derived(test_a_py=suite("EMPTY", 3, [("test_a.py::EMPTY", None, "all 3 skipped")], executed=0),
                      test_b_py=suite())
        got = af.reconcile(run["suites"], listing(entry(X)))
        self.assertEqual(got["cleared"], [])
        self.assertEqual(got["empty"], ["test_a.py"])
        self.assertEqual([r["label"] for r in got["unknown"]], ["test_a.py::EMPTY"])
        self.assertIn("  EMPTY: test_a.py", outcome(run, listing(entry(X)))["lines"])


# ---------------------------------------------------------------------------
# AC3 — method-level, never suite-level
# ---------------------------------------------------------------------------

class AF3Matching(_Tmp):
    def _classes(self, run, doc):
        got = af.reconcile(run["suites"], doc)
        return {k: [r["label"] for r in got[k]] for k in ("accepted", "new", "cleared")}

    def test_a_null_subcase_entry_accepts_every_subcase_of_its_key(self):
        got = self._classes(derived(test_a_py=red((X, "(p='x1.md')"), (X, "(p='x9.md')"))), listing(entry(X)))
        self.assertEqual(got["accepted"], [f"{X} (p='x1.md')", f"{X} (p='x9.md')"])
        self.assertEqual(got["new"], [])

    def test_a_subcase_entry_accepts_only_that_subcase(self):
        got = self._classes(derived(test_a_py=red((X, "(n=1)"), (X, "(n=2)"))), listing(entry(X, subcase="(n=1)")))
        self.assertEqual((got["accepted"], got["new"]), ([f"{X} (n=1)"], [f"{X} (n=2)"]))

    def test_a_sibling_method_in_the_same_suite_is_new_never_accepted_by_suite(self):
        got = self._classes(derived(test_a_py=red((Y, None))), listing(entry(X)))
        self.assertEqual((got["accepted"], got["new"]), ([], [Y]))

    def test_a_listed_timeout_is_not_cleared_when_the_suite_now_fails_a_named_test(self):
        # A TIMEOUT that became an assertion failure is a change of character, not a clearing.
        doc = listing(entry("test_a.py::TIMEOUT"))
        got = self._classes(derived(test_a_py=red((X, None))), doc)
        self.assertEqual((got["new"], got["cleared"]), ([X], []))

    def test_a_listed_timeout_clears_when_its_suite_completes_green(self):
        got = self._classes(derived(test_a_py=suite(tests=5)), listing(entry("test_a.py::TIMEOUT")))
        self.assertEqual(got["cleared"], ["test_a.py::TIMEOUT"])

    # argus-a207's ruling 2 on review 269: AC3 is canon, the code is right, and the entry that no
    # longer clears must not sit listed in silence. `check` names it, with the way out.
    def test_a_listed_timeout_whose_suite_now_fails_by_name_is_named_as_stranded(self):
        doc = listing(entry("test_a.py::TIMEOUT"))
        result = outcome(derived(test_a_py=red((X, None)), test_b_py=suite()), doc)
        stranded = [line for line in result["lines"] if line.startswith("  stranded: ")]
        self.assertEqual(len(stranded), 1, result["lines"])
        self.assertIn("test_a.py::TIMEOUT", stranded[0])
        self.assertIn("remove or re-list it", stranded[0])
        self.assertEqual(result["exit"], 1, "X is new, so the verdict is unchanged by the extra line")

    def test_no_stranded_line_when_the_timeout_clears_the_suite_did_not_run_or_it_timed_out_again(self):
        doc = listing(entry("test_a.py::TIMEOUT"))
        for name, run in (("cleared", derived(test_a_py=suite(tests=5))),
                          ("absent", derived(test_b_py=suite())),
                          ("again", derived(test_a_py=suite("TIMEOUT", 0, [("test_a.py::TIMEOUT", None, "timed out")]),
                                            test_b_py=suite()))):
            with self.subTest(name):
                self.assertFalse([l for l in outcome(run, doc)["lines"] if "stranded" in l])

    def test_stranded_is_a_display_line_not_a_class_so_the_journal_keys_do_not_change(self):
        got = af.reconcile(derived(test_a_py=red((X, None)))["suites"], listing(entry("test_a.py::TIMEOUT")))
        self.assertEqual(set(got), {"accepted", "new", "unknown", "cleared", "empty", "unmeasured"})

    def test_an_identity_is_only_ever_an_exact_key_never_a_prefix(self):
        got = self._classes(derived(test_a_py=red(("test_a.py::K.test_xylophone", None))), listing(entry(X)))
        self.assertEqual(got["new"], ["test_a.py::K.test_xylophone"])


# ---------------------------------------------------------------------------
# AC4 — the list grows only by a named raise
# ---------------------------------------------------------------------------

class AF4Growth(_Tmp):
    ADD = ("add", X, "--kind", "stale-test", "--owner", "talos", "--task", "f015aaaaaaaa")

    def _refused(self, path, *args):
        before = path.read_bytes()
        proc = self.cli(path, *args)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertEqual(path.read_bytes(), before, "a refused write changed the file's bytes")
        return proc

    def test_add_without_by_writes_nothing_and_exits_two(self):
        path = self.list_file(af.empty_list())
        self._refused(path, *self.ADD, "--reason", f"{X} fails until the fixture moves")

    def test_add_with_a_reason_that_does_not_name_the_key_writes_nothing(self):
        path = self.list_file(af.empty_list())
        self._refused(path, *self.ADD, "--by", "talos-t102", "--reason", "it is red")

    def test_add_with_by_and_a_reason_naming_the_key_writes_the_entry_and_raises_the_ceiling(self):
        path = self.list_file(af.empty_list())
        proc = self.cli(path, *self.ADD, "--by", "talos-t102", "--reason", f"{X} fails until the fixture moves")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        doc = json.loads(path.read_text())
        self.assertEqual(doc["ceiling"], {"total": 1, "undispositioned": 0})
        self.assertEqual((doc["entries"][0]["key"], doc["entries"][0]["by"]), (X, "talos-t102"))
        self.assertIn(X, doc["entries"][0]["reason"])
        self.assertEqual(af.validate(doc), [])

    def test_no_command_but_seed_creates_an_undispositioned_entry(self):
        path = self.list_file(af.empty_list())
        proc = self.cli(path, "add", X, "--kind", af.UNDISPOSITIONED, "--owner", "o", "--task", "t",
                        "--by", "b", "--reason", X)
        self.assertEqual(proc.returncode, 2)     # not one of add's kinds
        self.assertEqual(json.loads(path.read_text()), af.empty_list())
        with self.assertRaises(af.GrowthRefused):
            af.set_entry(listing(entry(X, af.UNDISPOSITIONED)), key=X, subcase=None, kind=af.UNDISPOSITIONED,
                         reason="r", owner="o", task="t")

    def test_set_from_undispositioned_lowers_that_ceiling_and_remove_lowers_both(self):
        path = self.list_file(listing(entry(X, af.UNDISPOSITIONED), entry(Y, af.UNDISPOSITIONED)))
        proc = self.cli(path, "set", X, "--kind", "product", "--reason", "a real bug", "--owner", "talos",
                        "--task", "f015bbbbbbbb")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(path.read_text())["ceiling"], {"total": 2, "undispositioned": 1})
        proc = self.cli(path, "remove", Y, "--reason", f"{Y} was fixed")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(path.read_text())["ceiling"], {"total": 1, "undispositioned": 0})

    def _small_observed(self):
        return self.observed({
            "test_a.py": {"status": "RED", "tests": 4,
                          "attempts": [("script", 1, "", sef.unittest_fail("test_x (__main__.K)", "test_y (__main__.K)"))]},
            "test_b.py": {"status": "green", "tests": 3}})

    def test_seed_writes_one_undispositioned_method_level_entry_per_red_and_refuses_twice(self):
        path = self.list_file(af.empty_list())
        observed = self._small_observed()
        proc = self.cli(path, "seed", "--from", str(observed), "--by", "talos-t102", "--reason", "day-one seed")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        doc = json.loads(path.read_text())
        self.assertEqual([e["key"] for e in doc["entries"]], [X, Y])
        self.assertTrue(all(e["kind"] == af.UNDISPOSITIONED and e["subcase"] is None for e in doc["entries"]))
        self.assertEqual(doc["ceiling"], {"total": 2, "undispositioned": 2})
        self.assertEqual((doc["seed"]["count"], doc["seed"]["by"]), (2, "talos-t102"))
        self.assertEqual(af.validate(doc), [])
        self._refused(path, "seed", "--from", str(observed), "--by", "someone", "--reason", "again")

    # argus-a207's ruling 5: a suite that cannot collect is a defect to fix, not a red to accept.
    def test_seed_skips_a_suite_that_fails_with_no_named_test_and_keeps_method_keys_and_timeouts(self):
        run = derived(test_a_py=red((X, None)),
                      test_c_py=suite("RED", 0, [("test_c.py::RED", None, "ImportError at collection")]),
                      test_d_py=suite("ERROR", 0, [("test_d.py::ERROR", None, "SyntaxError")]),
                      test_t_py=suite("TIMEOUT", 0, [("test_t.py::TIMEOUT", None, "timed out")]))
        seeded = af.seed(af.empty_list(), run, by="talos-t104", reason="seed", at="2026-10-04T00:00:00Z",
                         commit="c" * 12, manifest_sha256="m" * 64)
        self.assertEqual([e["key"] for e in seeded["entries"]], [X, "test_t.py::TIMEOUT"])
        self.assertEqual(af.validate(seeded), [])
        later = outcome(run, seeded)
        self.assertIn("  new: test_c.py::RED (RED)", later["lines"], "a collection failure stays new in every run")
        self.assertIn("  new: test_d.py::ERROR (ERROR)", later["lines"])

    # argus-a207's ruling 6: an interrupted write leaves the previous list whole.
    def test_an_interrupted_write_leaves_the_previous_list_whole_and_no_temp_file(self):
        from unittest import mock
        path = self.list_file(listing(entry(X)))
        before = path.read_bytes()
        with mock.patch("lib.accepted_failures.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                af.write(path, listing(entry(X), entry(Y)))
        self.assertEqual(path.read_bytes(), before, "the list was changed by a write that did not finish")
        self.assertEqual([p.name for p in path.parent.glob("*.tmp")], [], "a temp file was left behind")

    def test_a_finished_write_replaces_the_list_in_one_step_and_leaves_no_temp_file(self):
        path = self.list_file(listing(entry(X)))
        doc = listing(entry(X), entry(Y))
        self.assertEqual(af.write(path, doc), af.dumps(doc))
        self.assertEqual(path.read_bytes(), af.dumps(doc))
        self.assertEqual([p.name for p in path.parent.glob("*.tmp")], [])

    def test_a_write_to_a_hand_edited_list_is_refused_not_quietly_repaired(self):
        doc = listing(entry(X))
        doc["ceiling"]["total"] = 9
        path = self.list_file(doc)
        before = path.read_bytes()
        proc = self.cli(path, "remove", X, "--reason", "gone")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("ceiling.total is 9", proc.stdout)
        self.assertEqual(path.read_bytes(), before)


# ---------------------------------------------------------------------------
# AC5 — a hand-edited or malformed list is caught
# ---------------------------------------------------------------------------

class AF5HandEdit(_Tmp):
    def _defect_of(self, doc, needle):
        result = outcome(derived(test_a_py=red((X, None))), doc)
        self.assertEqual(result["exit"], 1, result)
        self.assertTrue(result["lines"][0].startswith("accepted-failures: LIST DEFECT — "), result["lines"])
        self.assertIn(needle, "\n".join(result["lines"]))
        proc = self.cli(self.list_file(doc), "check", "--from-archive", str(self.observed({"test_a.py": sef.GREEN})))
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("LIST DEFECT", proc.stdout.splitlines()[0])
        self.assertEqual(proc.stdout.count("accepted-failures:"), 1, "more than one summary line")

    def test_a_ceiling_hand_raised_above_its_count(self):
        doc = listing(entry(X))
        doc["ceiling"]["total"] = 5
        self._defect_of(doc, "ceiling.total is 5 but the list has 1 entries")

    def test_an_undispositioned_ceiling_that_disagrees_with_its_count(self):
        doc = listing(entry(X, af.UNDISPOSITIONED))
        doc["ceiling"]["undispositioned"] = 0
        self._defect_of(doc, "ceiling.undispositioned is 0 but the list has 1")

    def test_a_kind_outside_the_enum(self):
        self._defect_of(listing(entry(X, kind="flaky")), "kind 'flaky' is not one of")

    def test_a_missing_reason_owner_or_by(self):
        for field in ("reason", "owner", "by"):
            with self.subTest(field=field):
                self._defect_of(listing(entry(X, **{field: ""})), f"{field} is missing")

    def test_a_task_is_required_unless_undispositioned(self):
        self._defect_of(listing(entry(X, task=None)), "task is missing")
        self.assertEqual(af.validate(listing(entry(X, af.UNDISPOSITIONED))), [])

    def test_a_duplicate_key_and_subcase(self):
        doc = listing(entry(X), entry(X))
        self._defect_of(doc, "duplicate (key, subcase)")

    def test_an_empty_or_unmeasured_key_is_never_an_entry(self):
        self._defect_of(listing(entry("test_a.py::EMPTY")), "never an entry")

    def test_a_collection_or_import_failure_is_never_an_entry(self):
        # argus-a207's ruling 5: listing `<suite>::RED` would let a later failure BY NAME read as a clearing.
        for tail in ("RED", "ERROR"):
            with self.subTest(tail):
                self._defect_of(listing(entry(f"test_a.py::{tail}")), "defect to fix, never an entry")

    def test_the_release_capture_and_check_spell_a_long_defect_list_the_same_way(self):
        # Five defects: both print the first three and say how many more, from ONE formatter (AC5).
        doc = listing(*[entry(f"test_a.py::K.test_{n}", owner="") for n in range(5)])
        defects = af.validate(doc)
        self.assertEqual(len(defects), 5)
        text = af.problems_text(defects)
        self.assertTrue(text.endswith("(and 2 more)"), text)
        result = outcome(derived(test_a_py=red((X, None))), doc)
        self.assertEqual(result["lines"][0], "accepted-failures: LIST DEFECT — " + text)
        self.assertEqual(result["lines"][1:], [f"  list defect: {d}" for d in defects[3:]])
        red_suite = {"status": "RED", "tests": 1,
                     "attempts": [("script", 1, "", sef.unittest_fail("test_x (__main__.K)"))]}
        captured = self.classify(self.folder({"test_a.py": red_suite}, listed=doc))
        self.assertEqual(captured.baseline["problem"], text, "the capture spells the defects differently from check")

    def test_the_release_capture_records_the_same_defect_and_every_red_reads_unknown(self):
        doc = listing(entry(X))
        doc["ceiling"]["total"] = 5
        defect = af.validate(doc)[0]
        red_suite = {"status": "RED", "tests": 1,
                     "attempts": [("script", 1, "", sef.unittest_fail("test_x (__main__.K)"))]}
        result = self.classify(self.folder({"test_a.py": red_suite}, listed=doc))
        self.assertIn(defect, result.baseline["problem"])
        self.assertEqual(result.baseline["problem"], af.problems_text(af.validate(doc)))
        self.assertEqual((result.classes["accepted"], result.classes["new"], result.classes["unknown"]), ([], [], [X]))
        self.assertIn(defect, outcome(derived(test_a_py=red((X, None))), doc)["lines"][0])

    def test_an_unreadable_list_is_exit_two_not_a_defect(self):
        path = self.list_file(raw=b"{not json")
        proc = self.cli(path, "check", "--from-archive", str(self.observed({"test_a.py": sef.GREEN})))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("not readable JSON", proc.stderr)

    def test_an_absent_list_is_the_empty_list(self):
        proc = self.cli(self.tmp / "no-such-list.json", "check", "--from-archive",
                        str(self.observed({"test_a.py": sef.GREEN})))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("(0 entries, 0 undispositioned)", proc.stdout)


# ---------------------------------------------------------------------------
# AC6 — four outcomes, told apart by exit code and first line
# ---------------------------------------------------------------------------

class AF6Outcomes(_Tmp):
    def _from_archive(self, doc, suites, *extra):
        observed = self.observed(suites)
        return self.cli(self.list_file(doc), "check", "--from-archive", str(observed), *extra)

    def test_exit_zero_when_tests_executed_and_nothing_is_new(self):
        proc = self._from_archive(listing(entry(X)), {
            "test_a.py": {"status": "RED", "tests": 4, "attempts": [("script", 1, "", sef.unittest_fail("test_x (__main__.K)"))]},
            "test_b.py": sef.GREEN})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertRegex(proc.stdout.splitlines()[0], r"^accepted-failures: [0-9a-f]{12} \(1 entries, 0 undispositioned\) — 2 suites ran, 7 tests executed: 1 accepted, 0 new, 0 cleared$")

    def test_exit_one_names_each_new_identity(self):
        proc = self._from_archive(af.empty_list(), {
            "test_a.py": {"status": "RED", "tests": 4, "attempts": [("script", 1, "", sef.unittest_fail("test_x (__main__.K)"))]}})
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn(f"  new: {X}", proc.stdout)

    def test_exit_two_for_usage_an_unreadable_list_or_an_unreadable_archive(self):
        self.assertEqual(self.cli(self.list_file(af.empty_list()), "check", "--bogus").returncode, 2)
        proc = self.cli(self.list_file(af.empty_list()), "check", "--from-archive", str(self.tmp / "nowhere"))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertTrue(proc.stderr.startswith("accepted-failures: ERROR — "), proc.stderr)

    # argus-a207's ruling 4 on review 269: exit 2 for "a runner that differs from its committed source"
    # rested on observe_runner raising ValueError and no test ever made it raise, and the same clause
    # swallowed a corrupt archive's JSONDecodeError under the runner's message.
    def test_exit_two_when_the_observer_refuses_a_runner_that_differs_from_its_committed_source(self):
        import contextlib
        import importlib.util
        import io
        from unittest import mock
        spec = importlib.util.spec_from_file_location("af_cli_under_test", CLI)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        err = io.StringIO()
        with mock.patch.object(sc, "observe_runner",
                               side_effect=ValueError("runner differs from the named committed source")), \
                contextlib.redirect_stderr(err):
            code = cli.main(["--list", str(self.list_file(af.empty_list())), "check"])
        self.assertEqual(code, 2, err.getvalue())
        self.assertEqual(err.getvalue().strip(),
                         "accepted-failures: ERROR — runner differs from the named committed source")

    def test_a_corrupt_archive_is_exit_two_in_its_own_words_not_the_runner_message(self):
        observed = self.observed({"test_a.py": sef.GREEN})
        (observed / "manifest.json").write_text("{not json", encoding="utf-8")
        proc = self.cli(self.list_file(af.empty_list()), "check", "--from-archive", str(observed))
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("not readable JSON", proc.stderr)
        self.assertIn("a corrupt archive", proc.stderr)
        self.assertNotIn("runner differs", proc.stderr)

    def test_exit_three_when_the_observer_is_incomplete(self):
        run = derived(test_a_py=suite())
        run["observer_complete"], run["observer_errors"] = False, ["attempt 1: no retained stdout"]
        result = outcome(run, af.empty_list())
        self.assertEqual(result["exit"], 3)
        self.assertTrue(result["lines"][0].startswith("accepted-failures: CANNOT ANSWER — observer archive incomplete"))

    def test_exit_three_when_any_suite_is_unmeasured(self):
        run = derived(test_a_py=suite(), test_u_py=suite("UNMEASURED", 0, [("test_u.py::UNMEASURED", None, "no verdict")]))
        result = outcome(run, af.empty_list())
        self.assertEqual(result["exit"], 3)
        self.assertIn("UNMEASURED: test_u.py", result["lines"][0])

    def test_a_run_that_executed_nothing_never_exits_zero(self):
        run = derived(test_a_py=suite("EMPTY", 3, [("test_a.py::EMPTY", None, "all 3 skipped")], executed=0))
        result = outcome(run, af.empty_list())
        self.assertEqual(result["exit"], 3)
        self.assertIn("zero tests executed", result["lines"][0])
        self.assertIn("  EMPTY: test_a.py", result["lines"])

    def test_empty_suites_are_named_on_their_own_line_in_every_run_and_never_listed(self):
        run = derived(test_a_py=suite(), test_e_py=suite("EMPTY", 2, [("test_e.py::EMPTY", None, "all 2 skipped")], executed=0))
        result = outcome(run, af.empty_list())
        self.assertEqual(result["exit"], 0)
        self.assertIn("  EMPTY: test_e.py", result["lines"])
        self.assertNotIn("test_e.py::EMPTY", "\n".join(l for l in result["lines"] if not l.startswith("  EMPTY")))

    def test_a_synthetic_identity_is_marked_so_a_timeout_never_reads_like_an_assertion(self):
        run = derived(test_a_py=suite("TIMEOUT", 0, [("test_a.py::TIMEOUT", None, "timed out")]), test_b_py=suite())
        result = outcome(run, af.empty_list())
        self.assertIn("  new: test_a.py::TIMEOUT (TIMEOUT)", result["lines"])

    def test_an_accepted_identity_prints_its_listed_reason_beside_its_current_detail(self):
        run = derived(test_a_py=red((X, None, "AssertionError: 3 != 4")), test_b_py=suite())
        line = next(l for l in outcome(run, listing(entry(X, reason="the fixture moved")))["lines"] if "accepted: " in l)
        self.assertIn("listed stale-test: the fixture moved", line)
        self.assertIn("now: AssertionError: 3 != 4", line)


# ---------------------------------------------------------------------------
# AC8 — one home
# ---------------------------------------------------------------------------

def second_readers(tools_dir: Path) -> list:
    """Every place outside lib/accepted_failures.py and outside the tests that OPENS the list file:
    `file:scope` strings.

    The file is named by the identifier LIST_REL or a string constant containing 'accepted-failures.json'
    that is not a docstring. A read is open(), .read_text(), .read_bytes(), json.load() or json.loads(),
    and it is a second reader when its receiver or arguments name the file, directly or through a name
    assigned from an expression that does. Other reads in the same function are not. A call into the
    owner (af.read, af.parse, af.archive_bytes) is not a read here: that is the one home doing its job.
    Reading a member of an archive by the record's own name (suite_capture.ARCHIVED_LIST) is a different
    act, on a copy, and is not the tracked file.

    THE WALL, stated so the next hand does not call it "no code" (review 269 finding 7): this scans
    `vault/tools/**/*.py` minus `tests/` and minus the owner, and nothing else. A reader in `.tropo/scripts/`,
    in `.github/`, or in a test fixture is OUTSIDE it. What the check proves is "no tool code under
    vault/tools reads the file", not "no code reads it"."""
    import ast
    owner = tools_dir / "lib" / "accepted_failures.py"
    found = []
    for path in sorted(tools_dir.rglob("*.py")):
        if path == owner or "tests" in path.relative_to(tools_dir).parts or "__pycache__" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, OSError, UnicodeDecodeError):
            continue
        scopes = [(tree, "<module>")] + [(n, n.name) for n in ast.walk(tree)
                                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for scope, name in scopes:
            docstrings = set()
            for node in ast.walk(scope):
                if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body \
                        and isinstance(node.body[0], ast.Expr) and isinstance(getattr(node.body[0], "value", None), ast.Constant):
                    docstrings.add(id(node.body[0].value))
            # A function's own body only: nested functions are scopes of their own.
            def own(node):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child is not scope:
                        continue
                    yield child
                    yield from own(child)
            nodes = list(own(scope))

            def names_file(node):
                return any((isinstance(n, ast.Name) and n.id == "LIST_REL")
                           or (isinstance(n, ast.Attribute) and n.attr == "LIST_REL")
                           or (isinstance(n, ast.Constant) and isinstance(n.value, str)
                               and "accepted-failures.json" in n.value and id(n) not in docstrings)
                           for n in ast.walk(node))
            # One step of data flow: a name assigned from an expression that names the file.
            tainted = {t.id for n in nodes if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None
                       and names_file(n.value)
                       for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}

            def touches(node):
                return names_file(node) or any(isinstance(n, ast.Name) and n.id in tainted for n in ast.walk(node))
            for n in nodes:
                if not isinstance(n, ast.Call):
                    continue
                func = n.func
                is_read = ((isinstance(func, ast.Name) and func.id == "open")
                           or (isinstance(func, ast.Attribute)
                               and func.attr in ("read_text", "read_bytes", "open", "load", "loads")))
                if is_read and touches(n):     # the read's receiver or arguments name the list path
                    found.append(f"{path.relative_to(tools_dir).as_posix()}:{name}")
                    break
    return found


class AF8OneHome(unittest.TestCase):
    def test_no_code_outside_the_one_home_reads_the_list_file(self):
        self.assertEqual(second_readers(TOOLS), [], "a second reader of accepted-failures.json grew back")

    def test_the_detector_sees_a_planted_second_reader(self):
        """The wall must be able to fail: a scratch tool tree with a reader planted in one function."""
        with tempfile.TemporaryDirectory(prefix="t-af8-") as tmp:
            tools = Path(tmp) / "tools"
            (tools / "lib").mkdir(parents=True)
            (tools / "lib" / "accepted_failures.py").write_text("LIST_REL = 'x'\n")
            (tools / "tropo-clean.py").write_text("from lib import accepted_failures as af\n"
                                                  "def go(root):\n    return af.read(root / af.LIST_REL)\n")
            self.assertEqual(second_readers(tools), [])
            (tools / "tropo-second.py").write_text(
                "def peek(root):\n"
                "    return open(root / 'vault/tools/tests/accepted-failures.json').read()\n")
            self.assertEqual(second_readers(tools), ["tropo-second.py:peek"])
            (tools / "tropo-third.py").write_text(   # through a variable, the way a real hand would write it
                "from lib import accepted_failures as af\n"
                "def peek(root):\n"
                "    path = root / af.LIST_REL\n"
                "    return path.read_text()\n")
            self.assertEqual(second_readers(tools), ["tropo-second.py:peek", "tropo-third.py:peek"])
            (tools / "tropo-unrelated.py").write_text(   # names the file in text and reads OTHER files: not a reader
                "from lib import accepted_failures as af\n"
                "def record(folder):\n"
                "    note = {'path': af.LIST_REL}\n"
                "    return (folder / 'summary.json').read_text(), note\n")
            self.assertEqual(second_readers(tools), ["tropo-second.py:peek", "tropo-third.py:peek"])

    def test_the_runner_names_no_environmental_skip(self):
        runner = sc.load_runner(TOOLS / "tropo-run-suites.py")
        self.assertEqual(runner.ENVIRONMENTAL_SKIPS, {})
        self.assertTrue(callable(getattr(runner, "main", None)), "the mechanism must stay")

    def test_the_two_suite_health_copies_carry_no_standing_annotations_and_run_the_same_command(self):
        copies = [STUDIO / "agents/sa/sa.suite-health/sa.suite-health.md",
                  STUDIO / "vault/session-agents/319af20d.md"]
        missing = [str(p) for p in copies if not p.is_file()]
        if missing:
            self.skipTest("this tree does not carry the suite-health definitions: " + ", ".join(missing))
        commands = []
        for path in copies:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("## Standing Annotations", text, f"{path.name} still carries a Standing Annotations row")
            lines = [l.strip() for l in text.splitlines() if l.strip().startswith("python3 vault/tools/tropo-run-suites.py")]
            self.assertEqual(len(lines), 1, f"{path.name}: {lines}")
            commands.append(lines[0])
        self.assertEqual(commands[0], commands[1], "the two copies' run commands differ")
        self.assertIn("--include-slow", commands[0])


# ---------------------------------------------------------------------------
# AC10 — a shipped Studio starts with no accepted failures
# ---------------------------------------------------------------------------

class AF10ShippedStudioStartsEmpty(_Tmp):
    """The mechanism (named here, as the spec asks): the build's tools-copy step skips the list file, so
    a box carries none, and `tropo-accepted-failures.py check` reads an absent list as the empty one
    (AF5HandEdit.test_an_absent_list_is_the_empty_list) and the capture archives the empty form
    (S12TheListIsArchived.test_an_absent_list_is_archived_as_the_empty_form_and_every_red_is_new)."""

    def _builder(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("_build_release_af10", TOOLS / "tropo-build-release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_the_tools_copy_step_leaves_a_seeded_list_out_of_the_box(self):
        source = self.tmp / "source"
        seeded = listing(entry(X, af.UNDISPOSITIONED))
        for rel, body in (("vault/tools/tropo-tool.py", "print('x')\n"), ("vault/tools/lib/helper.py", "X = 1\n"),
                          ("vault/tools/tests/test_thing.py", "import unittest\n"),
                          (af.LIST_REL, af.dumps(seeded).decode())):
            path = source / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
        box = self.tmp / "box"
        box.mkdir()
        builder = self._builder()
        from contextlib import redirect_stdout
        import io
        from unittest import mock
        with mock.patch.object(builder, "DRY_RUN", False), redirect_stdout(io.StringIO()):
            copied = builder.step_3b_copy_vault_tools(str(box), source_tree=str(source))
        self.assertEqual(copied, 3, "the three ordinary files ship")
        for rel in ("vault/tools/tropo-tool.py", "vault/tools/lib/helper.py", "vault/tools/tests/test_thing.py"):
            self.assertTrue((box / rel).is_file(), rel)
        self.assertFalse((box / af.LIST_REL).exists(), "a shipped Studio must not carry this Studio's list")

    def test_the_excluded_path_is_the_lists_own_constant_not_a_second_spelling(self):
        builder = self._builder()
        self.assertEqual(builder.VAULT_TOOLS_EXCLUDE_FILES, {af.LIST_REL[len("vault/tools/"):]})

    @staticmethod
    def _list_problems(data: bytes) -> list:
        """What a COMMITTED list must satisfy: it validates, and its seed record agrees with its entries
        (unseeded and empty, or seeded and holding entries).

        NOT "equals the empty form". The old assertion made the AC9 seed commit turn this test red, and the
        seed commit has to stay independently revertible, so the only escape was editing the test inside it
        (blocking finding 1 of review 269; argus-a207's ruling 1: fix before merge, not in the seed commit)."""
        doc = af.parse(data)
        problems = af.validate(doc)
        if (doc.get("seed") is None) != (doc.get("entries") == []):
            problems.append("the seed record and the entries disagree: seeded with no entries, or entries with no seed")
        return problems

    def test_the_list_this_tree_lands_is_valid_and_its_seed_record_agrees_with_its_entries(self):
        self.assertEqual(self._list_problems((STUDIO / af.LIST_REL).read_bytes()), [])

    def test_that_predicate_accepts_the_empty_form_and_a_seeded_list_and_refuses_a_disagreement(self):
        self.assertEqual(self._list_problems(af.dumps(af.empty_list())), [], "the empty form")
        seeded = af.seed(af.empty_list(), derived(test_a_py=red((X, None))), by="talos-t104", reason="seed",
                         at="2026-10-04T00:00:00Z", commit="c" * 12, manifest_sha256="m" * 64)
        self.assertEqual(self._list_problems(af.dumps(seeded)), [], "the list the AC9 seed commit lands")
        entries_without_seed = dict(seeded, seed=None)
        self.assertTrue(self._list_problems(af.dumps(entries_without_seed)), "entries but no seed record")
        seed_without_entries = dict(af.empty_list(), seed={"count": 0})
        self.assertTrue(self._list_problems(af.dumps(seed_without_entries)), "a seed record but no entries")


# ---------------------------------------------------------------------------
# AC11 — the capture's timeout is a declared constant
# ---------------------------------------------------------------------------

class AF11CaptureTimeout(_Tmp):
    def _options_of(self, **kw):
        """The runner options a capture passes, without running the suites."""
        from unittest import mock
        self.assertIsNone(os.environ.get(sc.NESTED_ENV),
                          "premise: no capture marker inherited from outside this suite "
                          "(f015f43f4fcc); with one, capture() returns SKIPPED before the "
                          "runner these checks watch")
        root = sef.make_root(self.tmp, {"test_ok.py": sef.PASSING})
        seen = {}

        def stop(runner_path, folder, options, tests_dir=None, configure=None):
            seen["options"] = list(options)
            raise sc.CaptureIncomplete("stopped after the options were recorded")
        folder = self.tmp / "folder"
        folder.mkdir()
        proof = {"release_commit": sef.head_of(root), "content_sha256": "d" * 64}
        with mock.patch.object(sc, "run_probes", return_value=sef.PROBES_OK), \
                mock.patch.object(sc, "observe_runner", side_effect=stop):
            sc.capture(folder, proof, root=root, **kw)
        return seen["options"]

    @staticmethod
    def _timeout(options):
        return options[options.index("--timeout") + 1]

    def test_with_no_timeout_the_capture_passes_the_declared_constant(self):
        self.assertEqual(sc.CAPTURE_TIMEOUT_SECONDS, 1980)
        self.assertEqual(self._timeout(self._options_of()), "1980")

    def test_the_timeout_flag_still_overrides_it(self):
        self.assertEqual(self._timeout(self._options_of(timeout=77)), "77")

    def test_the_two_checks_above_pass_when_a_release_capture_runs_this_suite(self):
        """f015f43f4fcc: a release capture runs every suite with its own
        TROPO_SUITE_CAPTURE_ACTIVE set. Inherited, it made capture() write SKIPPED before it
        reached the runner these checks watch, so both errored with KeyError: 'options' in
        every capture since AF11 landed. Run exactly the way the capture runs it: this file
        as a script, that variable set, one of the two checks named."""
        env = {**os.environ, sc.NESTED_ENV: "0123456789abcdef"}
        ran = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()),
             "AF11CaptureTimeout.test_with_no_timeout_the_capture_passes_the_declared_constant"],
            env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        self.assertIn("Ran 1 test", ran.stderr, "the named check did not run: " + ran.stderr[-300:])

    def test_a_failed_scrub_check_does_not_print_the_environment(self):
        """Argus A230 (4283): assertNotIn(name, os.environ) formats the WHOLE mapping when it
        fails, and a capture archives that text, so unrelated credentials would be archived.
        The hooks check below is failed on purpose (the scrub replaced by nothing) in a child
        process whose environment carries a sentinel; the sentinel must not come back out."""
        sentinel = "synthetic-only-sentinel-4283"
        code = (
            "import sys, unittest\n"
            f"sys.path[:0] = [{str(TESTS)!r}, {str(TOOLS)!r}]\n"
            "import test_accepted_failures as m\n"
            "m.setUpModule = lambda: None\n"
            "name = 'AF11CaptureTimeout.test_the_scrub_puts_an_inherited_marker_back_for_whatever_runs_next'\n"
            "result = unittest.TextTestRunner(stream=sys.stderr).run(\n"
            "    unittest.defaultTestLoader.loadTestsFromName(name, m))\n"
            "sys.exit(0 if result.wasSuccessful() else 1)\n")
        ran = subprocess.run([sys.executable, "-B", "-c", code],
                             env={**os.environ, "AF11_SENTINEL_4283": sentinel},
                             capture_output=True, text=True, timeout=120)
        out = ran.stdout + ran.stderr
        self.assertEqual(ran.returncode, 1, "premise: with the scrub gone, the hooks check must fail")
        self.assertIn("the scrub left the marker in place", out, "premise: it must fail for that reason")
        self.assertFalse(sentinel in out, "a failed scrub check printed the environment")

    def test_the_scrub_puts_an_inherited_marker_back_for_whatever_runs_next(self):
        """The module hides the marker from its own checks and returns it afterwards, so a runner
        that shares one process between suites (pytest) hands the next suite the environment it
        found. The module's own hooks are called here around a marker this test sets."""
        from unittest import mock
        with mock.patch.dict(os.environ, {sc.NESTED_ENV: "0123456789abcdef"}):
            setUpModule()
            # assertFalse, never assertNotIn(name, os.environ): a failing assertNotIn prints the
            # whole mapping, and a capture archives that text (Argus A230, 4283).
            self.assertFalse(sc.NESTED_ENV in os.environ, "the scrub left the marker in place")
            tearDownModule()
            self.assertEqual(os.environ.get(sc.NESTED_ENV), "0123456789abcdef",
                             "the marker was not put back")

    def test_the_timeout_does_not_depend_on_a_baseline_document_any_more(self):
        for gone in ("timeout_for", "resolve_baseline", "bootstrap_from_capture", "BOOTSTRAP_REL"):
            self.assertFalse(hasattr(sc, gone), f"suite_capture still has {gone}")


if __name__ == "__main__":
    unittest.main()
