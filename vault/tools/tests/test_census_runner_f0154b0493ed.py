#!/usr/bin/env python3
"""Tests for the landing census runner (run_census_f0154b0493ed.py) and for ReadersAgree, the text check of dev-spec
f0154b0493ed AC22. Talos T106.

The runner's verdict is what A209 reads: a suite is green, or red in exactly the way the parent was red, or it differs.
The cases that matter are the ones where a weaker rule would pass: a second failure hidden behind the same first
failure, and a suite that was green and is now red. ReadersAgree is a text check: it proves the words in five places
agree, not that the tool behaves (the tool's own suite does that).

Run with PYTHONPATH unset: python3 -B vault/tools/tests/test_census_runner_f0154b0493ed.py
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

spec = importlib.util.spec_from_file_location("run_census_f0154b0493ed", HERE / "run_census_f0154b0493ed.py")
census_mod = importlib.util.module_from_spec(spec)
sys.modules["run_census_f0154b0493ed"] = census_mod
spec.loader.exec_module(census_mod)


def red(*names):
    # Synthetic completed unittest bytes for pure comparator/throwaway-repository tests.
    failures = sum(n.startswith("FAIL: ") for n in names)
    errors = sum(n.startswith("ERROR: ") for n in names)
    stderr = "\n".join(names) + "\n\nRan 5 tests in 0.001s\n\nFAILED (failures={}, errors={})\n".format(failures, errors)
    return {"status": "RED", "tests": 5, "detail": names[0] if names else "", "failing": sorted(names), "seconds": 0.1,
            "direct": {"returncode": 1, "timed_out": False, "stdout": "", "stderr": stderr}}


GREEN = {"status": "green", "tests": 5, "detail": "", "seconds": 0.1}


def stand_in_runner(suite, status="RED", tests=2):
    """A tropo-run-suites stand-in for tests that need a canned row. It answers --json with that row and defines the one
    function the census asks of a runner, `_suite_env`, for the Studio root above it. The real runner is exercised by
    OwnEnvironment below; this one only fixes the status so the direct run is the thing under test."""
    return ("import json, os\nfrom pathlib import Path\n"
            "ROOT = Path(__file__).resolve().parents[2]\n"
            "def _suite_env():\n"
            "    env = os.environ.copy()\n"
            "    env['PYTHONPATH'] = os.pathsep.join([str(ROOT), str(ROOT / 'vault' / 'tools')])\n"
            "    return env\n"
            "if __name__ == '__main__':\n"
            "    print(json.dumps({'results': [{'suite': %r, 'status': %r, 'tests': %d}]}))\n"
            % (suite + ".py", status, tests))


class FindReaders(unittest.TestCase):
    TESTS = {
        "test_reads_alpha.py": "x = 'vault/tools/lib/alpha_thing.py'",
        "test_reads_stem.py": "import alpha_thing",
        "test_reads_nothing.py": "import unrelated",
        "mutate_alpha.py": "ANCHOR = 'alpha_thing.py'",
        "test_word.py": "the word alpha_thing_extra appears but not the file",
    }

    def test_a_reader_is_found_by_path_name_or_stem_and_the_rest_are_not(self):
        suites, harnesses, zero = census_mod.find_readers(["vault/tools/lib/alpha_thing.py"], self.TESTS)
        self.assertEqual(suites, ["test_reads_alpha", "test_reads_stem"])
        self.assertEqual(harnesses, ["mutate_alpha"])
        self.assertEqual(zero, [])

    def test_a_changed_file_nobody_reads_is_named(self):
        _s, _h, zero = census_mod.find_readers(["vault/tools/lib/lonely_file.py"], self.TESTS)
        self.assertEqual(zero, ["vault/tools/lib/lonely_file.py"])

    def test_a_changed_test_is_the_change_not_a_reader_of_it(self):
        suites, _h, zero = census_mod.find_readers(["vault/tools/tests/test_reads_alpha.py"], self.TESTS)
        self.assertEqual((suites, zero), ([], []))

    def test_a_name_shorter_than_six_characters_is_a_word_not_a_file(self):
        self.assertEqual(census_mod.names_of("lib/ab.py"), {"lib/ab.py"})
        self.assertIn("alpha_thing.py", census_mod.names_of("vault/tools/lib/alpha_thing.py"))


class EvidencePaths(unittest.TestCase):
    """f015251568b4: a crew evidence file's bare basename (report.md, control.log, result.json, README.md) is a common word,
    so a suite that mentioned one read as a reader of every landing that carried one. At the cutover's V gate that was 76 of
    123 reruns, most of an hour of both heavy slots. No test reads those paths: only the WHOLE path of one is still a name."""

    EVIDENCE = (
        "agents/talos/.tropo-capsule/workspace/t117/job26/report.md",
        "agents/argus/transfers/A216.md",
        "boards/releases/f015a51c6467.json",
        "playbook-runs/agent-activation-talos-T117-2026-10-11/run.jsonl",
        "vault/events/streams/b51c083be28ac6fe.jsonl",
        ".tropo-studio/tool-log/7ccc1735fd34dba3/claude-x.jsonl",
    )
    NOT_EVIDENCE = (
        "agents/talos/lineage.jsonl",
        "vault/pipeline-runs/f015a51c6467-run.md",
        "agents/talos/.tropo-capsule/memory/agent-memory.md",
        "boardsmith/report.md",                                   # a folder that only starts like boards
        "vault/eventsource/report.md",
        "agents/talos/.tropo-capsule/workspace_notes/report.md",
    )

    def naming(self, *names):
        return {"test_reads_{}.py".format(i): "x = {!r}".format(name) for i, name in enumerate(names)}

    def test_an_evidence_path_is_a_name_only_as_a_whole(self):
        for path in self.EVIDENCE:
            self.assertEqual(census_mod.names_of(path), {path}, path)

    def test_a_landing_that_changes_only_crew_evidence_has_no_readers(self):
        for path in self.EVIDENCE:
            base = path.rsplit("/", 1)[1]
            tests = self.naming(base, base.rsplit(".", 1)[0], "the common word report.md")
            suites, harnesses, zero = census_mod.find_readers([path], tests)
            self.assertEqual((suites, harnesses, zero), ([], [], [path]), path)

    def test_a_test_that_names_the_whole_evidence_path_is_still_a_reader(self):
        for path in self.EVIDENCE:
            suites, _h, zero = census_mod.find_readers([path], self.naming(path))
            self.assertEqual((suites, zero), (["test_reads_0"], []), path)

    def test_a_product_file_keeps_its_readers(self):
        suites, _h, zero = census_mod.find_readers(
            ["vault/tools/tropo-validate.py"], self.naming("tropo-validate.py", "import tropo_validate", "nothing"))
        self.assertEqual((suites, zero), (["test_reads_0", "test_reads_1"], []))

    def test_paths_that_only_look_like_evidence_keep_their_basenames(self):
        for path in self.NOT_EVIDENCE:
            self.assertGreater(len(census_mod.names_of(path)), 1, path)
            base = path.rsplit("/", 1)[1]
            suites, _h, _z = census_mod.find_readers([path], self.naming(base))
            self.assertEqual(suites, ["test_reads_0"], path)

    def test_a_changed_file_with_no_name_of_six_characters_is_read_by_nobody(self):
        """An empty name set used to compile to an empty pattern, which matches every test: such a file read as read by all."""
        self.assertEqual(census_mod.names_of("a.md"), set())
        suites, _h, zero = census_mod.find_readers(["a.md"], self.naming("anything at all"))
        self.assertEqual((suites, zero), ([], ["a.md"]))


def regex_find_readers(changed, tests):
    """The reader finder as it stood before f015251568b4 (one alternation regex per changed file), kept here as the oracle for
    the substring search that replaced it. The names still come from census_mod.names_of, so only the matching differs."""
    readers, per = {}, {}
    for path in changed:
        if path.startswith(census_mod.TESTS + "/"):
            continue
        pattern = re.compile("|".join(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])"
                                      for n in sorted(census_mod.names_of(path), key=len, reverse=True)))
        hits = [name for name, text in tests.items() if pattern.search(text)]
        per[path] = len(hits)
        for name in hits:
            readers.setdefault(Path(name).stem, set()).add(path)
    suites = sorted(stem for stem in readers if stem.startswith("test_"))
    harnesses = sorted(stem for stem in readers if not stem.startswith("test_"))
    return suites, harnesses, sorted(path for path, n in per.items() if n == 0)


class SubstringSearchEqualsTheRegex(unittest.TestCase):
    """The per-file alternation regex did not finish in an hour over 559 changed files; the same names under the same
    boundary rule by str.find took 2.7 s (Argus A216). The rule: no word character (Unicode) or hyphen either side."""

    PIECES = ["alpha_thing.py", "alpha_thing", "vault/tools/lib/alpha_thing.py", "beta-name.md", "beta_name", "gamma.json",
              "-", "_", " ", "\n", "/", ".", "'", "a", "Z", "7", "é", "٣", "Ⅰ", "²", "—", "x" * 3]
    # No file with an empty name set: the regex form matched EVERY test for one (EvidencePaths cures that on purpose).
    CHANGED = ["vault/tools/lib/alpha_thing.py", "docs/beta-name.md", "agents/talos/lineage.jsonl",
               "vault/tools/tests/test_inner.py", "agents/talos/.tropo-capsule/workspace/t/gamma.json"]

    def corpus(self, rng):
        names = ["test_a.py", "test_b.py", "mutate_c.py", "check_d.py", "test_e.py", "acceptance_control_f.py"]
        return {name: "".join(rng.choice(self.PIECES) for _ in range(rng.randint(1, 14))) for name in names}

    def test_the_two_agree_on_four_hundred_random_corpora(self):
        import random
        rng = random.Random(20261011)
        hit_somewhere = 0
        for _ in range(400):
            tests = self.corpus(rng)
            changed = rng.sample(self.CHANGED, rng.randint(1, len(self.CHANGED)))
            want = regex_find_readers(changed, tests)
            self.assertEqual(census_mod.find_readers(changed, tests), want, (changed, tests))
            hit_somewhere += bool(want[0] or want[1])
        self.assertGreater(hit_somewhere, 40, "the corpora rarely produced a reader: the comparison proved little")

    def test_a_boundary_decides_each_neighbour_class(self):
        # The stem is the name under test (the file's other names, the path and `alpha_thing.py`, are absent from every text).
        for text, expected in (("alpha_thing", True), (" alpha_thing ", True), ("(alpha_thing)", True), ("'alpha_thing'", True),
                               ("xalpha_thing", False), ("alpha_thingx", False), ("-alpha_thing", False),
                               ("alpha_thing-", False), ("_alpha_thing", False), ("alpha_thing_", False),
                               ("alpha_thing7", False), ("éalpha_thing", False), ("٣alpha_thing", False),
                               ("alpha_thingⅠ", False), ("—alpha_thing—", True),
                               ("alpha_thingalpha_thing", False), ("alpha_thingalpha_thing alpha_thing", True)):
            got = census_mod.find_readers(["vault/tools/lib/alpha_thing.py"], {"test_t.py": text})[0] == ["test_t"]
            self.assertEqual(got, expected, repr(text))
            self.assertEqual(census_mod.find_readers(["vault/tools/lib/alpha_thing.py"], {"test_t.py": text}),
                             regex_find_readers(["vault/tools/lib/alpha_thing.py"], {"test_t.py": text}), repr(text))


class FailingTests(unittest.TestCase):
    def test_every_failure_is_collected_not_the_first(self):
        output = ("ERROR: test_a (m.C)\n----\nTraceback\nFAIL: test_b (m.D)\nFAIL: test_b (m.D)\nOK-ish line\n")
        self.assertEqual(census_mod.failing_tests(output), ["ERROR: test_a (m.C)", "FAIL: test_b (m.D)"])


class Verdict(unittest.TestCase):
    def test_green_at_the_tip_needs_no_parent_run(self):
        self.assertEqual(census_mod.verdict(GREEN, None), "green")

    def test_the_same_failing_set_is_identical(self):
        self.assertEqual(census_mod.verdict(red("FAIL: a (m.C)"), red("FAIL: a (m.C)")), "identical")

    def test_a_second_failure_behind_the_same_first_failure_differs(self):
        tip, parent = red("FAIL: a (m.C)", "FAIL: b (m.C)"), red("FAIL: a (m.C)", "FAIL: b (m.C)")
        tip["failing"], parent["failing"] = ["FAIL: a (m.C)", "FAIL: b (m.C)"], ["FAIL: a (m.C)"]
        parent["detail"] = tip["detail"] = "FAIL: a (m.C)"       # the runner's one-line detail cannot see the difference
        self.assertEqual(census_mod.verdict(tip, parent), "differs")

    def test_red_at_the_tip_and_green_at_the_parent_differs(self):
        self.assertEqual(census_mod.verdict(red("FAIL: a (m.C)"), GREEN), "differs")

    def test_red_with_no_parent_run_differs(self):
        self.assertEqual(census_mod.verdict(red("FAIL: a (m.C)"), None), "differs")

    def test_equal_unmeasured_statuses_are_never_identical(self):
        for status in ("EMPTY", "TIMEOUT", "NO-MATCH", "RUNNER-OUTPUT-NOT-JSON"):
            with self.subTest(status=status):
                row = {"status": status, "tests": 0, "detail": "same detail", "seconds": 1}
                self.assertEqual(census_mod.verdict(dict(row), dict(row)), "differs")

    def test_red_without_complete_direct_evidence_is_never_identical(self):
        good = red("FAIL: test_a (m.C)")
        bad_rows = [dict(good, direct={}), red(), dict(good, tests=4), dict(good, failing=[])]
        for change in ({"returncode": 0}, {"returncode": -9}, {"timed_out": True},
                       {"stderr": "FAIL: test_a (m.C)\n"},
                       {"stderr": good["direct"]["stderr"].replace("failures=1", "failures=2")},
                       {"stderr": good["direct"]["stderr"] + "Traceback: crashed after tests\n"}):
            bad_rows.append(dict(good, direct=dict(good["direct"], **change)))
        for row in bad_rows:
            with self.subTest(row=row):
                self.assertEqual(census_mod.verdict(row, row), "differs")
                self.assertEqual(census_mod.verdict(good, row), "differs")
                self.assertEqual(census_mod.verdict(row, good), "differs")

    PROJECTION = "FAIL: test_projection (__main__.EgressTests) (projection='012345abcdef.md', mode='private')"

    def test_only_the_generated_filename_changes_and_raw_lines_survive(self):
        parent = red(self.PROJECTION)
        tip = red(self.PROJECTION.replace("012345abcdef", "abcdef012345"))
        before = json.dumps([tip, parent])
        self.assertEqual(census_mod.verdict(tip, parent), "identical")
        self.assertEqual(json.dumps([tip, parent]), before)

    def test_normalization_removed_makes_the_positive_control_fail(self):
        parent = red(self.PROJECTION)
        tip = red(self.PROJECTION.replace("012345abcdef", "abcdef012345"))
        with mock.patch.object(census_mod, "comparison_failures", sorted):
            self.assertEqual(census_mod.verdict(tip, parent), "differs")

    def test_real_test_class_subcase_and_failure_multiplicity_remain_distinct(self):
        for old, new in (("test_projection", "test_changed"), ("EgressTests", "DriftTests"),
                         ("private", "public"), ("projection=", "source="),
                         ("012345abcdef.md", "semantic.md")):
            with self.subTest(change=new):
                self.assertEqual(census_mod.verdict(red(self.PROJECTION.replace(old, new)),
                                                   red(self.PROJECTION)), "differs")
        extra = self.PROJECTION.replace("012345abcdef", "abcdef012345")
        self.assertEqual(census_mod.verdict(red(self.PROJECTION, extra), red(self.PROJECTION)), "differs")

    def test_hex_outside_projection_parameter_is_not_normalized(self):
        for line in ("FAIL: test_012345abcdef (m.C)",
                     "FAIL: test_a (m.C) (source='012345abcdef.md')",
                     "FAIL: test_a (m.C) (projection='012345abcdef.txt')",
                     'FAIL: test_a (m.C) (message="x, projection=\'012345abcdef.md\', y")',
                     "FAIL: test_a (m.C) (projection='012345ab.md')"):
            self.assertEqual(census_mod.verdict(red(line), red(line.replace("012345ab", "abcdef01"))), "differs")

    def test_a_different_status_differs(self):
        self.assertEqual(census_mod.verdict({"status": "TIMEOUT", "detail": "x"}, red("FAIL: a (m.C)")), "differs")


class RunSuiteEvidence(unittest.TestCase):
    """Bounded real subprocesses through production run_suite; no full Studio suite."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "vault/tools/tests").mkdir(parents=True)
        self.runner = self.root / census_mod.RUNNER
        self.runner.write_text(stand_in_runner("test_probe"))
        self.suite = self.root / "vault/tools/tests/test_probe.py"
        self.addCleanup(census_mod.release_runner_env)
        patcher = mock.patch.object(census_mod, "clean")
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_probe(self, extra=False):
        self.suite.write_text(
            "import secrets, unittest\n"
            "class EgressTests(unittest.TestCase):\n"
            " def test_projection(self):\n"
            "  with self.subTest(projection=secrets.token_hex(6)+'.md', mode='private'):\n"
            "   self.fail('known failure')\n"
            " def test_other(self):\n"
            + ("  self.fail('new regression')\n" if extra else "  pass\n")
            + "unittest.main()\n")
        return census_mod.run_suite(self.root, "test_probe", 5)

    def test_actual_completed_runs_normalize_and_an_added_failure_is_rejected(self):
        first, second, regressed = self.run_probe(), self.run_probe(), self.run_probe(extra=True)
        self.assertNotEqual(first["failing"], second["failing"])
        self.assertEqual(census_mod.verdict(second, first), "identical")
        self.assertEqual(census_mod.verdict(regressed, first), "differs")
        self.assertEqual(first["direct"]["returncode"], 1)
        self.assertIn("Ran 2 tests", first["direct"]["stderr"])
        with mock.patch.object(census_mod, "comparison_failures", sorted):
            self.assertEqual(census_mod.verdict(second, first), "differs")

    def test_actual_truncated_red_run_cannot_pass_even_against_itself(self):
        self.suite.write_text("import sys\nprint('FAIL: test_a (m.C)', file=sys.stderr)\nsys.exit(1)\n")
        row = census_mod.run_suite(self.root, "test_probe", 5)
        self.assertEqual(row["failing"], ["FAIL: test_a (m.C)"])
        self.assertEqual(census_mod.verdict(row, row), "differs")

    def test_actual_direct_timeout_keeps_partial_bytes_and_is_unproved(self):
        self.suite.write_text("import sys, time\nprint('FAIL: test_a (m.C)', file=sys.stderr, flush=True)\ntime.sleep(5)\n")
        row = census_mod.run_suite(self.root, "test_probe", 0.5)
        self.assertEqual(row["status"], "RED")
        self.assertTrue(row["direct"]["timed_out"])
        self.assertIsNone(row["direct"]["returncode"])
        self.assertEqual(row["failing"], ["FAIL: test_a (m.C)"])
        self.assertEqual(census_mod.verdict(row, row), "differs")


def timed_runner(suite, duration, sleep=0, tests=4):
    """A tropo-run-suites stand-in that keeps the real runner's one timeout rule: a suite that takes `duration` seconds
    (simulated, nothing waits for it) is green under `--timeout N` when N >= duration, and a TIMEOUT row with its partial
    test count otherwise; given no flag, N is the runner's own 600 s. Every argv it is handed is written beside it, and
    `sleep` makes it answer late, so the census's own wait can be told apart from the runner's."""
    return ("import json, sys, time\nfrom pathlib import Path\n"
            "args = sys.argv[1:]\n"
            "Path(__file__).with_name('argv.json').write_text(json.dumps(args))\n"
            "limit = int(args[args.index('--timeout') + 1]) if '--timeout' in args else 600\n"
            "time.sleep(%r)\n"
            "late = %r > limit\n"
            "row = {'suite': %r, 'status': 'TIMEOUT' if late else 'green', 'tests': %d,\n"
            "       'detail': 'exceeded %%ds' %% limit if late else ''}\n"
            "print(json.dumps({'results': [row]}))\n" % (sleep, duration, suite + ".py", tests))


class RunnerTimeout(unittest.TestCase):
    """f0153bf229e4: the per-suite timeout the census is told reaches the Studio's runner. Until it did, the runner stopped
    every suite at its own 600 s whatever the census was told, so a reader that needs longer (the extraction suite, about
    830 s) read TIMEOUT at both ends and the census failed on the instrument, not on the code."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "vault/tools/tests").mkdir(parents=True)
        self.runner = self.root / census_mod.RUNNER
        self.addCleanup(census_mod.release_runner_env)
        patcher = mock.patch.object(census_mod, "clean")     # the root is not a git worktree
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_probe(self, timeout, duration=700, sleep=0):
        self.runner.write_text(timed_runner("test_probe", duration, sleep))
        return census_mod.run_suite(self.root, "test_probe", timeout)

    def argv(self):
        return json.loads(self.runner.with_name("argv.json").read_text())

    def flag(self):
        argv = self.argv()
        self.assertIn("--timeout", argv, "the census gave the runner no --timeout")
        return argv[argv.index("--timeout") + 1]

    def test_a_suite_longer_than_the_runners_default_is_green_when_the_census_allows_it(self):
        row = self.run_probe(1800, duration=700)
        self.assertEqual((row["status"], row["tests"]), ("green", 4), row)
        self.assertEqual(self.flag(), "1800")

    def test_the_same_suite_is_the_runners_own_timeout_row_when_the_census_allows_less(self):
        row = self.run_probe(600, duration=700)
        self.assertEqual((row["status"], row["tests"], row["detail"]), ("TIMEOUT", 4, "exceeded 600s"), row)

    def test_every_other_flag_the_census_gave_the_runner_is_still_given(self):
        self.run_probe(1800)
        argv = self.argv()
        for flag in ("--json", "--include-environmental", "--include-slow"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--filter") + 1], "test_probe.py")

    def test_a_fractional_timeout_is_a_whole_second_flag_of_at_least_one(self):
        self.run_probe(0.5, duration=0)
        self.assertEqual(self.flag(), "1")

    def test_the_command_line_is_one_the_real_runner_accepts(self):
        """The real runner's flag is an int; a suite name that matches nothing makes it answer 'no suites matched' after
        its arguments parse, and an argument it refuses prints usage instead."""
        argv = census_mod.runner_argv("test_no_such_suite_f0153bf229e4", 1800)
        done = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, "no suites matched" in done.stderr, "usage:" in done.stderr),
                         (2, True, False), done.stderr)

    def test_the_census_waits_past_the_runner_so_the_runners_own_timeout_row_is_what_comes_back(self):
        """The runner takes 3 s to report a 2 s limit (its pytest re-measure runs after the wait): a census that waited
        only 2 s would answer in the runner's place and lose the partial test count."""
        row = self.run_probe(2, duration=700, sleep=3)
        self.assertEqual((row["status"], row["tests"], row["detail"]), ("TIMEOUT", 4, "exceeded 2s"), row)

    def test_a_runner_that_never_answers_is_still_the_censuss_own_timeout(self):
        with mock.patch.object(census_mod, "RUNNER_GRACE_SECONDS", 1):
            row = self.run_probe(1, duration=0, sleep=6)
        self.assertEqual((row["status"], row["tests"], row["detail"]),
                         ("TIMEOUT", None, "runner did not finish in 2s"), row)


REAL_RUNNER = ROOT / census_mod.RUNNER


def throwaway_studio(path):
    """A Studio root that holds the REAL tropo-run-suites, a `lib` package under vault/tools, and the namespace-package
    shadow `vault/tools/tests/lib` the real Studio has (the reason a bare direct run fails with 'cannot import name ...
    from lib (unknown location)' and not with 'No module named lib')."""
    for rel in ("vault/tools/tests/lib", "vault/tools/lib"):
        (path / rel).mkdir(parents=True)
    (path / "vault/tools/lib/probe_helper.py").write_text("VALUE = 1\n")
    (path / "vault/tools/tests/lib/shadow.py").write_text("SHADOW = True\n")
    shutil.copy(REAL_RUNNER, path / census_mod.RUNNER)


UNITTEST_SUITE = ("# reads alpha_thing.py\nimport unittest\nfrom lib import probe_helper\n"
                  "class ProbeTests(unittest.TestCase):\n"
                  " def test_value(self):\n  self.assertEqual(probe_helper.VALUE, 2)\n"
                  " def test_other(self):\n  pass\n"
                  "if __name__ == '__main__':\n unittest.main()\n")
#: No unittest.main(): a script run executes nothing and exits 0, which the runner re-measures under pytest.
BARE_SUITE = ("# reads alpha_thing.py\nfrom lib import probe_helper\n\n"
              "def test_value():\n    assert probe_helper.VALUE == 2, 'MESSAGE'\n\n"
              "def test_other():\n    assert True\n")


class OwnEnvironment(unittest.TestCase):
    """B2 (Argus 2618, Metis 677): the direct run that names a red suite's failing tests takes the environment the
    Studio's own runner gives it, and follows the runner into pytest. REAL runner, real subprocesses, no stand-in."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        throwaway_studio(self.root)
        self.suite = self.root / "vault/tools/tests/test_probe.py"
        self.addCleanup(census_mod.release_runner_env)
        patcher = mock.patch.object(census_mod, "clean")     # the root is not a git worktree
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_probe(self, text, timeout=120):
        self.suite.write_text(text)
        return census_mod.run_suite(self.root, "test_probe", timeout)

    # -- an import-crash suite reads as a gap in a bare environment, and as its failing set in the runner's own --------

    def test_a_suite_that_imports_lib_names_its_failing_test_under_the_runners_environment(self):
        row = self.run_probe(UNITTEST_SUITE)
        self.assertEqual(row["status"], "RED", row)
        self.assertEqual(row["direct"]["harness"], "unittest")
        self.assertEqual(row["failing"], ["FAIL: test_value (__main__.ProbeTests)"], row["direct"]["stderr"])
        self.assertNotIn("ImportError", row["direct"]["stderr"])
        self.assertEqual(census_mod.verdict(row, row), "identical")

    def test_the_bare_environment_makes_the_same_suite_a_gap_again(self):
        """The control: restore the old fallback (no PYTHONPATH of the runner's) and the import crash returns."""
        with mock.patch.object(census_mod, "runner_env", lambda _worktree: census_mod.clean_env()):
            row = self.run_probe(UNITTEST_SUITE)
        self.assertEqual(row["status"], "RED", row)
        self.assertIn("cannot import name 'probe_helper' from 'lib' (unknown location)", row["direct"]["stderr"])
        self.assertEqual(row["failing"], [])
        self.assertEqual(census_mod.verdict(row, row), "differs")

    # -- the runner's second measurement ---------------------------------------------------------------------------------

    def test_a_suite_the_runner_only_found_red_under_pytest_is_captured_under_pytest(self):
        row = self.run_probe(BARE_SUITE.replace("MESSAGE", "one is not two"))
        self.assertEqual(row["status"], "RED", row)
        self.assertIn("measured under pytest", row["detail"])
        self.assertEqual((row["direct"].get("harness"), row["direct"].get("after_silent_script_run")), ("pytest", True))
        self.assertEqual(row["direct"]["returncode"], 1)
        self.assertEqual(len(row["failing"]), 1, row["direct"]["stdout"])
        self.assertTrue(row["failing"][0].startswith("FAILED ") and row["failing"][0].endswith("test_probe.py::test_value"),
                        row["failing"])
        self.assertEqual(row["tests"], 2)                    # the runner's count equals what the footer says
        self.assertEqual(census_mod.verdict(row, row), "identical")

    def test_pytest_evidence_ignores_the_message_and_rejects_an_added_failure(self):
        first = self.run_probe(BARE_SUITE.replace("MESSAGE", "one is not two"))
        reworded = self.run_probe(BARE_SUITE.replace("MESSAGE", "a different sentence, same test"))
        regressed = self.run_probe(BARE_SUITE.replace("MESSAGE", "x").replace("assert True", "assert False"))
        self.assertEqual(census_mod.verdict(reworded, first), "identical")
        self.assertEqual(len(regressed["failing"]), 2, regressed["direct"]["stdout"])
        self.assertEqual(census_mod.verdict(regressed, first), "differs")

    def test_without_the_pytest_fallback_the_same_suite_is_unproved(self):
        """The control: the runner's trigger switched off, and the silent script run is all the census has."""
        with mock.patch.object(census_mod, "silent_script_run", lambda _direct: False):
            row = self.run_probe(BARE_SUITE.replace("MESSAGE", "one is not two"))
        self.assertEqual(row["status"], "RED", row)
        self.assertEqual((row["direct"]["harness"], row["direct"]["returncode"], row["failing"]), ("unittest", 0, []))
        self.assertEqual(census_mod.verdict(row, row), "differs")

    # -- the environment is read from each worktree's own runner, once, and given back --------------------------------------

    def test_the_environment_is_the_runners_with_the_callers_pythonpath_dropped_and_tmpdir_left_alone(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/the/callers/path", "TMPDIR": self.tmp.name}):
            env = census_mod.runner_env(self.root)
        self.assertEqual(env["PYTHONPATH"].split(os.pathsep), [str(self.root), str(self.root / "vault/tools")])
        self.assertEqual((env["TROPO_ORIGIN"], env["TMPDIR"]), ("test", self.tmp.name))
        self.assertIn("TROPO_TELEMETRY_ROOT", env)
        self.assertTrue(Path(env.get("TROPO_TELEMETRY_ROOT", "")).is_dir())
        census_mod.release_runner_env()
        self.assertFalse(Path(env.get("TROPO_TELEMETRY_ROOT", "")).exists())

    def test_each_worktree_gives_its_own_runners_environment_not_a_constant(self):
        other = Path(self.tmp.name).resolve() / "other"
        (other / "vault/tools").mkdir(parents=True)
        (other / census_mod.RUNNER).write_text("def _suite_env():\n    return {'PYTHONPATH': 'only-the-other'}\n")
        self.assertEqual(census_mod.runner_env(other)["PYTHONPATH"], "only-the-other")
        self.assertEqual(census_mod.runner_env(self.root)["PYTHONPATH"].split(os.pathsep)[0], str(self.root))

    def test_a_runner_that_will_not_say_leaves_the_row_unproved_and_runs_nothing_in_another_environment(self):
        (self.root / census_mod.RUNNER).write_text(
            "import json\nprint(json.dumps({'results': [{'suite': 'test_probe.py', 'status': 'RED', 'tests': 2}]}))\n")
        row = self.run_probe(UNITTEST_SUITE)
        self.assertEqual(row["status"], "RED", row)
        self.assertNotIn("direct", row)
        self.assertEqual(row["failing"], [])
        self.assertIn("no direct capture", row["detail"])
        self.assertEqual(census_mod.verdict(row, row), "differs")


def pytest_row(failed=("t.py::test_a",), errors=("t.py::test_b",), passed=3, skipped=1, message="assert 1 == 2"):
    """What `python3 -m pytest -q` writes, as a census row: the FAILED/ERROR summary and the one footer line."""
    names = ["FAILED " + n for n in failed] + ["ERROR " + n for n in errors]
    counts = [(len(failed), "failed"), (passed, "passed"), (skipped, "skipped"), (len(errors), "error")]
    footer = ", ".join("{} {}".format(n, word) for n, word in counts if n) + " in 0.02s"
    text = ("F.F.\n=== FAILURES ===\n(a test printed this)\nFAILED not-a-failure.py::test_x\n"
            "=========================== short test summary info ============================\n"
            + "".join("{} - {}\n".format(name, message) for name in names) + footer + "\n")
    return {"status": "RED", "tests": len(failed) + len(errors) + passed, "detail": names[0], "seconds": 0.1,
            "failing": sorted(names),
            "direct": {"harness": "pytest", "returncode": 1, "timed_out": False, "stdout": text, "stderr": ""}}


class PytestEvidence(unittest.TestCase):
    def test_the_same_set_is_identical_whatever_the_messages_say(self):
        self.assertEqual(census_mod.verdict(pytest_row(message="assert '/a/tip/x' == 1"),
                                            pytest_row(message="assert '/a/parent/x' == 1")), "identical")

    def test_a_test_that_prints_a_failed_line_is_not_a_failure(self):
        row = pytest_row()
        self.assertNotIn("FAILED not-a-failure.py::test_x", row["failing"])
        self.assertEqual(census_mod.failing_pytest(row["direct"]["stdout"]), row["failing"])

    def test_a_parameter_id_may_hold_the_separator(self):
        line = "FAILED t.py::test_param[x - y] - AssertionError: a..."
        text = "=== short test summary info ===\n" + line + "\n1 failed in 0.01s\n"
        self.assertEqual(census_mod.failing_pytest(text), ["FAILED t.py::test_param[x - y]"])
        naive = lambda tail: tail.split(" - ")[0]                       # the control: cut at the first ' - '
        with mock.patch.object(census_mod, "pytest_node_id", naive):
            self.assertEqual(census_mod.failing_pytest(text), ["FAILED t.py::test_param[x"])

    def test_distinct_tests_and_multiplicity_stay_distinct(self):
        base = pytest_row()
        for other in (pytest_row(failed=("t.py::test_c",)), pytest_row(failed=("t.py::test_a", "t.py::test_c")),
                      pytest_row(errors=()), pytest_row(failed=("t.py::TestK::test_a",))):
            with self.subTest(failing=other["failing"]):
                self.assertEqual(census_mod.verdict(other, base), "differs")

    def test_a_failed_and_an_error_of_one_test_are_two_failures(self):
        both = pytest_row(failed=("t.py::test_a",), errors=("t.py::test_a",))
        self.assertEqual(both["failing"], ["ERROR t.py::test_a", "FAILED t.py::test_a"])
        self.assertEqual(census_mod.verdict(both, both), "identical")
        self.assertEqual(census_mod.verdict(both, pytest_row(errors=())), "differs")

    def test_incomplete_pytest_bytes_are_never_identical(self):
        good = pytest_row()
        text = good["direct"]["stdout"]
        changes = [{"returncode": 2}, {"returncode": 0}, {"timed_out": True}, {"returncode": None},
                   {"stdout": text.replace("3 passed", "4 passed")},                       # a count the runner did not see
                   {"stdout": text.replace("1 error", "2 errors")},                         # an error with no name
                   {"stdout": text.replace("1 failed", "2 failed")},                        # a failure with no name
                   # Each of the next two keeps the TOTAL the runner saw (5), so only the count of names can catch it: a
                   # control whose total moved would be caught by the total and leave the name count unproved.
                   {"stdout": text.replace("1 failed, 3 passed", "2 failed, 2 passed")},    # a failure with no name
                   {"stdout": text.replace("3 passed, 1 skipped, 1 error", "2 passed, 1 skipped, 2 errors")},   # an error with none
                   {"stdout": text.replace("short test summary info", "something else")},
                   {"stdout": text.replace("1 skipped", "1 flaky")},                        # a word it cannot read
                   {"stdout": text.replace("3 passed", "3 passed, 2 passed")},              # a word twice
                   {"stdout": text + "Traceback: crashed after the footer\n"},
                   {"stdout": text.replace(" in 0.02s", "")},
                   {"stdout": ""}]
        for change in changes:
            row = dict(good, direct=dict(good["direct"], **change))
            with self.subTest(change=list(change)):
                self.assertEqual(census_mod.verdict(row, row), "differs")
                self.assertEqual(census_mod.verdict(good, row), "differs")
                self.assertEqual(census_mod.verdict(row, good), "differs")

    def test_a_count_the_runner_did_not_report_is_never_identical(self):
        good = pytest_row()
        self.assertEqual(census_mod.verdict(dict(good, tests=good["tests"] + 1), good), "differs")

    def test_a_unittest_capture_and_a_pytest_capture_are_never_identical(self):
        self.assertEqual(census_mod.verdict(red("FAIL: test_a (m.C)"), pytest_row()), "differs")
        self.assertEqual(census_mod.verdict(pytest_row(), red("FAIL: test_a (m.C)")), "differs")


class CensusEndToEnd(unittest.TestCase):
    """The production path over real git worktrees and the REAL runner: a suite that crashes at import in a bare
    environment is proved identical at both ends, and the census leaves nothing behind."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scratch = Path(self.tmp.name) / "scratch"
        self.scratch.mkdir()
        patched = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        patched["TMPDIR"] = str(self.scratch)
        patcher = mock.patch.dict(os.environ, patched, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # tempfile caches its folder after the first call: without this the scratch folder is never used and "nothing
        # left in it" would hold for any implementation.
        tempdir = mock.patch.object(tempfile, "tempdir", str(self.scratch))
        tempdir.start()
        self.addCleanup(tempdir.stop)
        self.repo = Path(self.tmp.name).resolve() / "repo"
        self.repo.mkdir()
        throwaway_studio(self.repo)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.org")
        self.git("config", "user.name", "t")
        (self.repo / "vault/tools/tests/test_probe.py").write_text(UNITTEST_SUITE)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True).stdout

    def commit(self, text):
        (self.repo / "vault/tools/lib/alpha_thing.py").write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")
        return self.git("rev-parse", "HEAD").strip()

    def census(self):
        parent = self.commit("1\n")
        tip = self.commit("2\n")
        return census_mod.census(self.repo, tip, parent, 120, log=lambda _line: None)

    def test_an_import_crash_in_a_bare_environment_is_proved_identical_in_the_runners(self):
        telemetry = []
        real = census_mod.runner_env

        def spy(worktree):
            env = real(worktree)
            telemetry.append(Path(env.get("TROPO_TELEMETRY_ROOT", "missing")))
            return env

        with mock.patch.object(census_mod, "runner_env", spy):
            result = self.census()
        self.assertEqual([r["verdict"] for r in result["suites"]], ["identical"], result["suites"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["suites"][0]["tip"]["failing"], ["FAIL: test_value (__main__.ProbeTests)"])
        self.assertEqual(len(telemetry), 2)                       # the tip's runner and the parent's, each asked once
        for folder in telemetry:
            self.assertTrue(str(folder).startswith(str(self.scratch)), folder)    # it was made where this test can see
            self.assertFalse(folder.exists(), folder)
        # Everything the census makes is gone: its scratch folder (worktrees, snapshot) and the telemetry folders above. The
        # runner's own `tropo-suite-telemetry-*` folder, made once per runner call, is the runner's and stays (its comment:
        # "the runner does not own the reader"); it is the only thing left.
        self.assertEqual([p.name for p in self.scratch.iterdir() if not p.name.startswith("tropo-suite-telemetry-")], [])
        self.assertEqual(census_mod._RUNNER_ENV, {})

    def test_the_bare_environment_leaves_the_census_unable_to_prove_it(self):
        with mock.patch.object(census_mod, "runner_env", lambda _worktree: census_mod.clean_env()):
            result = self.census()
        self.assertEqual([r["verdict"] for r in result["suites"]], ["differs"])
        self.assertFalse(result["ok"])


class CensusOnAThrowawayRepo(unittest.TestCase):
    """Real git, real worktrees, an injected runner that reads the file the worktree actually holds."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scratch_root = Path(self.tmp.name) / "scratch"
        self.scratch_root.mkdir()
        patched = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        patched["TMPDIR"] = str(self.scratch_root)
        patcher = mock.patch.dict(os.environ, patched, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.repo = Path(self.tmp.name) / "repo"
        (self.repo / "vault/tools/tests").mkdir(parents=True)
        (self.repo / "vault/tools/lib").mkdir(parents=True)
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.org")
        self.git("config", "user.name", "t")
        (self.repo / "vault/tools/tests/test_reads_alpha.py").write_text("import 'vault/tools/lib/alpha_thing.py'\n")
        (self.repo / "vault/tools/tests/mutate_alpha.py").write_text("'alpha_thing.py'\n")
        (self.repo / "vault/tools/lib/lonely_file.py").write_text("1\n")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True)

    def commit(self, text):
        (self.repo / "vault/tools/lib/alpha_thing.py").write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "c")
        return subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()

    @staticmethod
    def runner(worktree, suite, timeout):
        text = (Path(worktree) / "vault/tools/lib/alpha_thing.py").read_text()
        if text.startswith("BROKEN"):
            return red(*[line for line in text.splitlines()[1:] if line])
        return dict(GREEN)

    def run_census(self, parent_text, tip_text):
        parent = self.commit(parent_text)
        (self.repo / "vault/tools/lib/lonely_file.py").write_text("2\n")
        tip = self.commit(tip_text)
        return census_mod.census(self.repo, tip, parent, 60, runner=self.runner, log=lambda _line: None), parent, tip

    def test_green_to_green_is_ok_and_names_the_harness_and_the_lonely_file(self):
        result, parent, tip = self.run_census("GOOD 1\n", "GOOD 2\n")
        self.assertTrue(result["ok"])
        self.assertEqual([r["verdict"] for r in result["suites"]], ["green"])
        self.assertEqual((result["tip"], result["parent"]), (tip, parent))
        self.assertEqual(result["harnesses"], ["mutate_alpha"])
        self.assertEqual(result["zero_readers"], ["vault/tools/lib/lonely_file.py"])
        self.assertEqual(result["summary"], {"green": 1, "identical": 0, "differs": 0, "suites": 1})
        json.dumps(result)

    def test_red_at_both_ends_in_the_same_way_is_identical_and_ok(self):
        result, _p, _t = self.run_census("BROKEN 1\nFAIL: a (m.C)\n", "BROKEN 2\nFAIL: a (m.C)\n")
        self.assertEqual([r["verdict"] for r in result["suites"]], ["identical"])
        self.assertTrue(result["ok"])

    def test_green_at_the_parent_and_red_at_the_tip_is_not_ok(self):
        result, _p, _t = self.run_census("GOOD\n", "BROKEN\nFAIL: a (m.C)\n")
        self.assertEqual([r["verdict"] for r in result["suites"]], ["differs"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["suites"][0]["parent"]["status"], "green")      # the parent worktree held the parent

    def test_an_added_failure_is_not_ok_though_the_first_failure_is_the_same(self):
        result, _p, _t = self.run_census("BROKEN\nFAIL: a (m.C)\n", "BROKEN\nFAIL: a (m.C)\nFAIL: b (m.C)\n")
        self.assertEqual([r["verdict"] for r in result["suites"]], ["differs"])
        self.assertFalse(result["ok"])

    def test_equal_unproved_rows_fail_the_census_without_changing_summary_schema(self):
        parent, tip = self.commit("GOOD 1\n"), self.commit("GOOD 2\n")
        for status in ("EMPTY", "TIMEOUT", "NO-MATCH", "RUNNER-OUTPUT-NOT-JSON", "RED"):
            with self.subTest(status=status):
                row = {"status": status, "tests": 0, "detail": "same", "failing": []}
                result = census_mod.census(self.repo, tip, parent, 5,
                                           runner=lambda *args: dict(row), log=lambda line: None)
                self.assertFalse(result["ok"])
                self.assertEqual(result["summary"], {"green": 0, "identical": 0, "differs": 1, "suites": 1})

    def test_the_scratch_worktrees_are_gone_afterwards(self):
        self.run_census("GOOD 1\n", "GOOD 2\n")
        listed = subprocess.run(["git", "-C", str(self.repo), "worktree", "list"], capture_output=True, text=True,
                                check=True).stdout.strip().splitlines()
        self.assertEqual(len(listed), 1, listed)
        self.assertEqual(list(self.scratch_root.iterdir()), [])

    def test_only_refuses_a_suite_that_does_not_read_the_change(self):
        parent = self.commit("GOOD 1\n")
        tip = self.commit("GOOD 2\n")
        with self.assertRaises(SystemExit):
            census_mod.census(self.repo, tip, parent, 60, only=["test_nobody"], runner=self.runner,
                              log=lambda _line: None)

    def test_list_prints_the_readers_without_running_anything(self):
        parent = self.commit("GOOD 1\n")
        tip = self.commit("GOOD 2\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = census_mod.main(["--tip", tip, "--parent", parent, "--out", str(Path(self.tmp.name) / "x.json"),
                                    "--repo", str(self.repo), "--list"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["suites"], ["test_reads_alpha"])
        self.assertFalse((Path(self.tmp.name) / "x.json").exists())

    # -- generated state (T106, found rehearsing AC22): a fresh worktree carries none of what git ignores ---------------

    INDEX = "vault/00-index.jsonl"

    def with_an_index_in_the_source(self):
        (self.repo / ".gitignore").write_text(self.INDEX + "\n")
        (self.repo / "vault").mkdir(exist_ok=True)
        (self.repo / self.INDEX).write_text("the index\n")

    def census_reading_the_index(self, tamper=False):
        """Every run starts as run_suite does (clean) and records what the generated index holds, then fails the same way."""
        seen = []

        def runner(worktree, suite, timeout):
            census_mod.clean(worktree)
            path = Path(worktree) / self.INDEX
            seen.append(path.read_text() if path.exists() else None)
            if tamper:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("a suite rewrote the index\n")
            return red("FAIL: a (m.C)")

        parent = self.commit("GOOD 1\n")
        tip = self.commit("GOOD 2\n")
        result = census_mod.census(self.repo, tip, parent, 60, runner=runner, log=lambda _line: None)
        return result, seen

    def test_the_suite_sees_the_studios_generated_state_at_the_tip_and_at_the_parent(self):
        self.with_an_index_in_the_source()
        result, seen = self.census_reading_the_index()
        self.assertEqual(seen, ["the index\n", "the index\n"])          # tip, then parent: both ran, both saw it
        self.assertEqual([r["verdict"] for r in result["suites"]], ["identical"])

    def test_a_suite_that_rewrites_the_state_does_not_leak_into_the_next_run(self):
        self.with_an_index_in_the_source()
        _result, seen = self.census_reading_the_index(tamper=True)
        self.assertEqual(seen, ["the index\n", "the index\n"])

    def test_the_check_can_fail_without_the_seed(self):
        """The control for the two tests above: with seeding switched off the same scenario sees no index at all."""
        self.with_an_index_in_the_source()
        with mock.patch.object(census_mod, "seed_generated", lambda *a, **k: None):
            _result, seen = self.census_reading_the_index()
        self.assertEqual(seen, [None, None])

    def test_a_path_the_source_lacks_is_removed_from_the_worktree_so_both_ends_are_alike(self):
        snapshot, worktree = Path(self.tmp.name) / "snap", Path(self.tmp.name) / "wt"
        snapshot.mkdir()
        (worktree / "vault").mkdir(parents=True)
        (worktree / self.INDEX).write_text("a stale index a suite generated\n")
        (worktree / "00-tropo-nav").mkdir()
        (worktree / "00-tropo-nav/page.md").write_text("stale\n")
        census_mod.seed_generated(snapshot, worktree)
        self.assertFalse((worktree / self.INDEX).exists())
        self.assertFalse((worktree / "00-tropo-nav").exists())

    def test_the_result_records_which_generated_paths_the_source_had_and_no_machine_path(self):
        self.with_an_index_in_the_source()
        result, _seen = self.census_reading_the_index()
        present = result["generated_state"]["present"]
        self.assertEqual(sorted(k for k, v in present.items() if v), [self.INDEX])
        self.assertEqual(sorted(present), sorted(census_mod.GENERATED_STATE))
        self.assertFalse(result["generated_state"]["state_source_explicit"])
        self.assertNotIn(str(self.repo), json.dumps(result))

    def state_source_fixture(self):
        """Two roots, all ten paths, distinguishable bytes; real direct-run evidence on both arms."""
        source = Path(self.tmp.name) / "state-source"
        source.mkdir()
        directories = {".tropo-studio/locks", ".tropo-studio/shards", "00-tropo-nav"}
        payloads = {}
        (self.repo / ".gitignore").write_text("\n".join(SEEDED) + "\n")
        for root, label in ((self.repo, "repository"), (source, "explicit")):
            payloads[label] = {}
            for rel in SEEDED:
                path = root / rel
                if rel in directories:
                    path = path / "probe"
                path.parent.mkdir(parents=True, exist_ok=True)
                payloads[label][rel] = label + ": " + rel
                path.write_text(payloads[label][rel])
        (self.repo / census_mod.RUNNER).write_text(stand_in_runner("test_reads_alpha", tests=1))
        (self.repo / "vault/tools/tests/test_reads_alpha.py").write_text(
            "# reader of alpha_thing.py\nimport json, unittest\nfrom pathlib import Path\n"
            "class StateProbe(unittest.TestCase):\n"
            " def test_state(self):\n"
            "  result = {}\n"
            "  for rel in " + repr(SEEDED) + ":\n"
            "   path = Path(rel)\n"
            "   if path.is_dir(): path = path / 'probe'\n"
            "   result[rel] = path.read_text()\n"
            "  print(json.dumps(result))\n"
            "  self.fail('known baseline failure')\n"
            "unittest.main()\n")
        parent, tip = self.commit("GOOD 1\n"), self.commit("GOOD 2\n")
        return source, payloads, parent, tip

    def state_source_cli(self, parent, tip, source=None, script=None):
        out = Path(self.tmp.name) / "census.json"
        command = [sys.executable, "-B", str(script or HERE / "run_census_f0154b0493ed.py"),
                   "--repo", str(self.repo), "--parent", parent, "--tip", tip,
                   "--out", str(out), "--timeout", "5"]
        if source is not None:
            command.extend(["--state-source", str(source)])
        proc = subprocess.run(command, capture_output=True, text=True, env=census_mod.clean_env(), timeout=20)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        result = json.loads(out.read_text())
        self.assertEqual(result["summary"], {"green": 0, "identical": 1, "differs": 0, "suites": 1})
        self.assertNotIn(str(self.repo), json.dumps(result) + proc.stdout)
        if source is not None:
            self.assertNotIn(str(source), json.dumps(result) + proc.stdout)
        return result

    @staticmethod
    def both_arms_state(result):
        row = result["suites"][0]
        return [json.loads(row[arm]["direct"]["stdout"]) for arm in ("tip", "parent")]

    def test_state_source_real_cli_seeds_both_arms_and_default_still_uses_repo(self):
        source, payloads, parent, tip = self.state_source_fixture()
        explicit = self.state_source_cli(parent, tip, source)
        self.assertEqual(self.both_arms_state(explicit), [payloads["explicit"]] * 2)
        self.assertEqual(explicit["generated_state"],
                         {"present": dict.fromkeys(SEEDED, True), "state_source_explicit": True})
        default = self.state_source_cli(parent, tip)
        self.assertEqual(self.both_arms_state(default), [payloads["repository"]] * 2)
        self.assertFalse(default["generated_state"]["state_source_explicit"])
        self.assertEqual((explicit["tip"], explicit["parent"]), (tip, parent))

    def test_state_source_control_ignoring_option_fails_the_both_arms_oracle(self):
        source, payloads, parent, tip = self.state_source_fixture()
        text = (HERE / "run_census_f0154b0493ed.py").read_text()
        anchor = "source = state_source_root(repo, state_source)"
        self.assertEqual(text.count(anchor), 1, "mutation anchor must occur exactly once")
        mutant = Path(self.tmp.name) / "ignore-state-source.py"
        mutant.write_text(text.replace(anchor, "source = state_source_root(repo, None)", 1))
        result = self.state_source_cli(parent, tip, source, script=mutant)
        observed = self.both_arms_state(result)
        self.assertEqual(observed, [payloads["repository"]] * 2)
        with self.assertRaises(AssertionError):
            self.assertEqual(observed, [payloads["explicit"]] * 2)

    def test_state_source_preserves_all_existing_positional_arguments(self):
        source, payloads, parent, tip = self.state_source_fixture()
        observed = []
        def runner(worktree, suite, timeout):
            census_mod.clean(worktree)
            observed.append((Path(worktree) / self.INDEX).read_text())
            return red("FAIL: test_a (m.C)")
        result = census_mod.census(self.repo, tip, parent, 5, None, runner, lambda line: None,
                                   state_source=source)
        self.assertEqual(observed, [payloads["explicit"][self.INDEX]] * 2)
        self.assertTrue(result["ok"])

    def test_state_source_invalid_input_is_reported_before_git_or_snapshot(self):
        for source in (Path(self.tmp.name) / "missing", self.repo / "vault/tools/lib/lonely_file.py"):
            with self.subTest(source=source):
                proc = subprocess.run([sys.executable, "-B", str(HERE / "run_census_f0154b0493ed.py"),
                                       "--repo", str(self.repo), "--parent", "invalid", "--tip", "invalid",
                                       "--out", str(Path(self.tmp.name) / "unused.json"),
                                       "--state-source", str(source)], capture_output=True, text=True, timeout=5)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("--state-source must name a readable directory", proc.stderr)
                self.assertNotIn(str(source), proc.stderr)
        with mock.patch.object(census_mod.os, "access", return_value=False), mock.patch.object(census_mod, "git") as git:
            with self.assertRaisesRegex(ValueError, "readable directory"):
                census_mod.census(self.repo, "invalid", "invalid", 5, state_source=self.repo)
            git.assert_not_called()

    def test_main_warns_when_the_source_has_no_generated_state_and_not_when_it_has_it(self):
        def result(there):
            return {"summary": {"suites": 0, "green": 0, "identical": 0, "differs": 0}, "ok": True, "harnesses": [],
                    "generated_state": {"present": {rel: there for rel in census_mod.GENERATED_STATE}}}

        for there, warned in ((False, True), (True, False)):
            out = io.StringIO()
            with mock.patch.object(census_mod, "census", return_value=result(there)), contextlib.redirect_stdout(out):
                census_mod.main(["--tip", "a", "--parent", "b", "--out", str(Path(self.tmp.name) / "x.json"),
                                 "--repo", str(self.repo)])
            self.assertEqual("WARNING" in out.getvalue(), warned, out.getvalue())
            if warned:
                self.assertIn("reads as identical", out.getvalue())


#: The generated state the census seeds, WRITTEN OUT HERE on purpose (A209's R1, gate of b86e8981e): a test that compared
#: the constant with itself could not see a path dropped from it, and a census run without the SQLite union reads every
#: reader suite that needs it as red at both ends, "identical": the blind pass the seeding exists to prevent. These ten
#: are what `git status --ignored` lists in a rebuilt Studio tree (A209 measured it); a newly generated path is added
#: here, in the runner, and in this list together.
SEEDED = (".tropo-studio/dirty-counter.json", ".tropo-studio/event-writer-instance.json",
          ".tropo-studio/gardener-wall-clock.json", ".tropo-studio/locks", ".tropo-studio/shards", "00-tropo-nav",
          "vault/00-archive-index.jsonl", "vault/00-index.jsonl", "vault/00-index.sqlite", "vault/00-project-tree.jsonl")


def list_problems(listed):
    """Why the runner's list is not the ten written out above (empty means it is)."""
    problems = ["a seeded path is missing from GENERATED_STATE: {}".format(p) for p in SEEDED if p not in listed]
    problems += ["GENERATED_STATE names a path this test does not know: {}".format(p) for p in listed if p not in SEEDED]
    if len(set(listed)) != len(listed):
        problems.append("GENERATED_STATE names a path twice")
    return problems


class GeneratedStateList(unittest.TestCase):
    def test_the_census_seeds_exactly_these_ten_paths(self):
        self.assertEqual(len(SEEDED), 10)
        self.assertEqual(list_problems(census_mod.GENERATED_STATE), [])

    def test_the_check_can_fail_when_a_path_is_dropped_or_added(self):
        """The control for the test above: the list without the SQLite union (A209's R1 mutation), with an extra path
        and with a repeated one each produce a problem that names it."""
        listed = list(census_mod.GENERATED_STATE)
        without = [p for p in listed if p != "vault/00-index.sqlite"]
        self.assertEqual(len(without), len(listed) - 1, "the mutation did not take")
        self.assertEqual(list_problems(without), ["a seeded path is missing from GENERATED_STATE: vault/00-index.sqlite"])
        self.assertEqual(list_problems(listed + ["vault/tracked-file.md"]),
                         ["GENERATED_STATE names a path this test does not know: vault/tracked-file.md"])
        self.assertEqual(list_problems(listed + [listed[0]]), ["GENERATED_STATE names a path twice"])

    def test_every_seeded_path_is_git_ignored_and_none_holds_a_tracked_file(self):
        """A seed overwrites its target, so a tracked path in the list would clobber tracked content in every census
        worktree. A directory pattern (locks/, 00-tropo-nav/) ignores a path only while it exists, so a child is probed."""
        if subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--is-inside-work-tree"], capture_output=True).returncode:
            self.skipTest("this tree is not a git work tree (a control's copy of vault/tools)")
        for rel in SEEDED:
            with self.subTest(path=rel):
                tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "--", rel], capture_output=True, text=True)
                self.assertEqual(tracked.stdout.strip(), "", "{} holds tracked files".format(rel))
                ignored = [subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", probe]).returncode == 0
                           for probe in (rel, rel + "/probe")]
                self.assertTrue(any(ignored), "{} is not git-ignored here".format(rel))


# ---------------------------------------------------------------------------------------------------------------
# ReadersAgree (AC22): the five places that tell an agent how to fold name the tool, fix N at begin and take the
# snapshot first. A text check: it proves the words agree, not that the tool behaves.

DOCS = {
    "playbook": "vault/playbooks/e2c7d185.md",
    "curator": "agents/sa/sa.memory-curator/sa.memory-curator.md",
    "curator (indexed copy)": "vault/session-agents/50c0bdce.md",
    "loop": "vault/files/4a895e0f.md",
    "fold rule": "vault/files/fold-your-own-memory-after-the-retirement-broadcast-with-f01543be8238.md",
}

#: the tool, then `begin`, then N fixed at begin, then the snapshot first, in that order and close together.
PASSAGE = re.compile(r"tropo-memory-fold\.py.{0,1200}?\bbegin\b.{0,600}?fixes (?:the boundary )?N\b.{0,300}?"
                     r"snapshot\W{0,4}first", re.DOTALL)

#: what each place must also say, beyond the shared passage
EXTRAS = {
    "playbook": [r"`status` and then `reconcile`|`status` and `reconcile`"],
    "curator": [r"`status` and then `reconcile`", r"frontmatter `last_curated_boundary` is the one authoritative"],
    "curator (indexed copy)": [r"`status` and then `reconcile`", r"frontmatter `last_curated_boundary` is the one authoritative"],
    "loop": [r"fold debt", r"tropo-memory-fold\.py status --agent <slug>`, then `reconcile"],
    "fold rule": [r"`last_fold`", r"one owner of the boundary"],
}


def agrees(name, text):
    """Why a place does not agree (a list; empty means it agrees)."""
    problems = []
    if not PASSAGE.search(text):
        problems.append("{}: no passage names tropo-memory-fold.py, begin, 'fixes N' and 'snapshot first' in that order".format(name))
    for extra in EXTRAS[name]:
        if not re.search(extra, text, re.IGNORECASE):
            problems.append("{}: missing {!r}".format(name, extra))
    return problems


class ReadersAgree(unittest.TestCase):
    def read(self, name):
        path = ROOT / DOCS[name]
        self.assertTrue(path.is_file(), "{} is not on disk: {}".format(name, DOCS[name]))
        return path.read_text(encoding="utf-8")

    def test_every_place_names_the_tool_and_fixes_n_at_begin_with_the_snapshot_first(self):
        problems = []
        for name in DOCS:
            problems += agrees(name, self.read(name))
        self.assertEqual(problems, [])

    def test_the_two_curator_copies_are_one_text(self):
        self.assertEqual(self.read("curator"), self.read("curator (indexed copy)"))

    def test_the_checker_can_fail(self):
        """A text check that every mutation passes proves nothing (the control for this class)."""
        for name in DOCS:
            text = self.read(name)
            for label, mutated in (("tool name", text.replace("tropo-memory-fold.py", "the fold tool")),
                                   ("snapshot first", re.sub(r"snapshot\W{0,4}first", "snapshot later", text)),
                                   ("N at begin", re.sub(r"fixes (?:the boundary )?N\b", "reads the end", text))):
                self.assertNotEqual(mutated, text, "{}: the mutation {} did not take".format(name, label))
                self.assertTrue(agrees(name, mutated), "{}: still agrees with the {} removed".format(name, label))


if __name__ == "__main__":
    unittest.main()
